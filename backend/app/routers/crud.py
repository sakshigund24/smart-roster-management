"""Generic CRUD for configuration entities. Every write is logged to the activity feed (with the acting user);
config writes also mark the current roster as 'stale' so the manager is prompted to review / minimal-change."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as M, schemas as S
from ..db import get_db
from ..engine.context import CALENDAR_LABELS, WEEKDAYS
from ..services.roster_service import log

router = APIRouter(prefix="/api", tags=["setup"])


def _emp(db, id_):
    e = db.get(M.Employee, id_) if id_ else None
    return e.name if e else f"#{id_}"


def _proc(db, id_):
    p = db.get(M.Process, id_) if id_ else None
    return f"{db.get(M.Brand, p.brand_id).name} · {p.name}" if p else f"#{id_}"


def describe(db, Model, obj) -> str:
    """Readable one-liner for the activity feed."""
    if Model is M.Employee:
        return f"employee {obj.name}"
    if Model is M.Pod:
        return f"pod {obj.name}" + (f" (lead {_emp(db, obj.lead_id)})" if obj.lead_id else "")
    if Model is M.Brand:
        return f"brand {obj.name}"
    if Model is M.Process:
        return f"process {_proc(db, obj.id)} [{obj.calendar_type}, min {obj.min_coverage}]"
    if Model is M.Assignment:
        return f"assignment {_emp(db, obj.employee_id)} → {_proc(db, obj.process_id)} ({obj.role}, {obj.allocation_pct}%)"
    if Model is M.CoverageOverride:
        when = WEEKDAYS[obj.weekday] if obj.weekday is not None else str(obj.on_date)
        return f"coverage rule {_proc(db, obj.process_id)} min {obj.min_staff} on {when}"
    if Model is M.Holiday:
        return f"holiday {obj.name} ({obj.date})"
    if Model is M.Leave:
        return f"{obj.type.lower().replace('_', ' ')} for {_emp(db, obj.employee_id)} on {obj.date} [{obj.status}]"
    return f"#{obj.id}"


def make_crud(path: str, Model, In, Out, label: str, extra_delete=None):
    Update = S.optional(In)

    @router.get(f"/{path}", response_model=list[Out], name=f"list_{path}")
    def list_(db: Session = Depends(get_db)):
        return db.scalars(select(Model).order_by(Model.id)).all()

    @router.post(f"/{path}", response_model=Out, status_code=201, name=f"create_{path}")
    def create(body: In, db: Session = Depends(get_db)):
        obj = Model(**body.model_dump())
        db.add(obj)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, f"{label} conflicts with an existing record (duplicate or invalid reference)")
        kind = "leave" if Model is M.Leave and obj.status == "APPROVED" else "config"
        log(db, kind, f"Added {describe(db, Model, obj)}", None, {"entity": path, "id": obj.id})
        db.commit()
        return obj

    @router.patch(f"/{path}/{{item_id}}", response_model=Out, name=f"update_{path}")
    def update(item_id: int, body: Update, db: Session = Depends(get_db)):
        obj = db.get(Model, item_id)
        if not obj:
            raise HTTPException(404, f"{label} not found")
        patch = body.model_dump(exclude_unset=True)
        merged = {k: getattr(obj, k) for k in In.model_fields}
        merged.update(patch)
        try:                                   # re-run the full validation on the merged record
            In(**merged)
        except ValidationError as e:
            raise HTTPException(422, "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
        old_status = getattr(obj, "status", None)
        for k, v in patch.items():
            setattr(obj, k, v)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, f"{label} update conflicts with an existing record")
        kind, verb = "config", "Updated"
        if Model is M.Leave and "status" in patch and patch["status"] != old_status:
            kind = "leave"
            verb = {"APPROVED": "Approved", "REJECTED": "Rejected"}.get(patch["status"], "Updated")
        log(db, kind, f"{verb} {describe(db, Model, obj)}", None, {"entity": path, "id": obj.id})
        db.commit()
        return obj

    @router.delete(f"/{path}/{{item_id}}", status_code=204, name=f"delete_{path}")
    def delete(item_id: int, db: Session = Depends(get_db)):
        obj = db.get(Model, item_id)
        if not obj:
            raise HTTPException(404, f"{label} not found")
        text = describe(db, Model, obj)
        if extra_delete:
            extra_delete(db, obj)
        db.delete(obj)
        log(db, "config", f"Removed {text}", None, {"entity": path, "id": item_id})
        db.commit()


def _pod_cleanup(db, pod):
    for e in db.scalars(select(M.Employee).where(M.Employee.pod_id == pod.id)):
        e.pod_id = None
    for b in db.scalars(select(M.Brand).where(M.Brand.pod_id == pod.id)):
        b.pod_id = None


def _emp_cleanup(db, emp):
    for p in db.scalars(select(M.Pod).where(M.Pod.lead_id == emp.id)):
        p.lead_id = None
    db.flush()


make_crud("pods", M.Pod, S.PodIn, S.PodOut, "Pod", _pod_cleanup)
make_crud("employees", M.Employee, S.EmployeeIn, S.EmployeeOut, "Employee", _emp_cleanup)
make_crud("brands", M.Brand, S.BrandIn, S.BrandOut, "Brand")
make_crud("processes", M.Process, S.ProcessIn, S.ProcessOut, "Process")
make_crud("assignments", M.Assignment, S.AssignmentIn, S.AssignmentOut, "Assignment")
make_crud("coverage-overrides", M.CoverageOverride, S.OverrideIn, S.OverrideOut, "Coverage rule")
make_crud("holidays", M.Holiday, S.HolidayIn, S.HolidayOut, "Holiday")
make_crud("leaves", M.Leave, S.LeaveIn, S.LeaveOut, "Leave")


@router.post("/assignments/bulk-brand", response_model=list[S.AssignmentOut], status_code=201)
def assign_to_brand(body: S.BulkBrandAssignIn, db: Session = Depends(get_db)):
    """Employee → brand assignment: assigns the employee to every active process of the brand (skips existing)."""
    emp, brand = db.get(M.Employee, body.employee_id), db.get(M.Brand, body.brand_id)
    if not emp or not brand:
        raise HTTPException(404, "employee or brand not found")
    if body.role not in ("PRIMARY", "BACKUP"):
        raise HTTPException(422, "role must be PRIMARY or BACKUP")
    out = []
    for p in db.scalars(select(M.Process).where(M.Process.brand_id == brand.id, M.Process.is_active.is_(True))):
        a = db.scalar(select(M.Assignment).where(M.Assignment.employee_id == emp.id, M.Assignment.process_id == p.id))
        if a is None:
            a = M.Assignment(employee_id=emp.id, process_id=p.id, role=body.role, allocation_pct=body.allocation_pct)
            db.add(a)
        out.append(a)
    db.flush()
    log(db, "config", f"Assigned {emp.name} to all {len(out)} process(es) of {brand.name} as {body.role}", None,
        {"entity": "assignments"})
    db.commit()
    return out


@router.get("/reference")
def reference(db: Session = Depends(get_db)):
    """Everything the UI needs to render names, groupings and dropdowns in one call."""
    def rows(Model, Out):
        return [Out.model_validate(r).model_dump(mode="json") for r in db.scalars(select(Model).order_by(Model.id))]
    return {
        "pods": rows(M.Pod, S.PodOut), "employees": rows(M.Employee, S.EmployeeOut),
        "brands": rows(M.Brand, S.BrandOut), "processes": rows(M.Process, S.ProcessOut),
        "assignments": rows(M.Assignment, S.AssignmentOut), "overrides": rows(M.CoverageOverride, S.OverrideOut),
        "calendar_types": CALENDAR_LABELS,
    }