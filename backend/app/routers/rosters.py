import csv
import io
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as M, schemas as S
from ..actor import current_actor
from ..config import SOLVER_TIME_LIMIT_SECONDS
from ..db import get_db
from ..engine import solver
from ..engine.context import WEEKDAYS
from ..engine.impact import analyze_change
from ..engine.loader import build_context, load_cells
from ..engine.suggest import suggest_for_gap
from ..engine.validator import validate
from ..services import roster_service as RS

router = APIRouter(prefix="/api", tags=["rosters"])


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/rosters")
def list_rosters(db: Session = Depends(get_db)):
    return [{"id": r.id, "year": r.year, "month": r.month, "status": r.status, "version": r.version}
            for r in db.scalars(select(M.Roster).order_by(M.Roster.year.desc(), M.Roster.month.desc()))]


@router.get("/profiles")
def profiles():
    return solver.PROFILE_LABELS


# ------------------------------------------------------------------ generation / minimal change
@router.post("/rosters/generate")
def generate(body: S.GenerateIn, db: Session = Depends(get_db)):
    r, changes, n = RS.generate_roster(db, body.year, body.month, body.profile, body.keep_locks,
                                       body.time_limit, body.vary)
    return {**RS.roster_payload(db, r), "diff": {"kind": "regenerate", "count": n, "changes": changes}}


@router.get("/rosters/by-month/{year}/{month}")
def by_month(year: int, month: int, db: Session = Depends(get_db)):
    r = db.scalar(select(M.Roster).where(M.Roster.year == year, M.Roster.month == month))
    if not r:
        raise HTTPException(404, "No roster generated for this month yet")
    return RS.roster_payload(db, r)


@router.post("/rosters/{roster_id}/minimal-change")
def minimal_change(roster_id: int, db: Session = Depends(get_db)):
    r = RS.get_roster(db, roster_id)
    r, changes, n, info = RS.minimal_change(db, r)
    return {**RS.roster_payload(db, r), "diff": {"kind": "minimal", "count": n, "changes": changes, **info}}


# ------------------------------------------------------------------ editing & resolutions
@router.post("/rosters/{roster_id}/edit")
def edit(roster_id: int, body: S.EditIn, db: Session = Depends(get_db)):
    r = RS.get_roster(db, roster_id)
    out = RS.apply_edits(db, r, body.edits, body.dry_run, body.add_assignment, body.guard, body.source, body.note)
    if not body.dry_run:
        out["roster"] = RS.roster_payload(db, r)
    return out


@router.get("/rosters/{roster_id}/suggestions")
def suggestions(roster_id: int, process_id: int, date: date, db: Session = Depends(get_db)):
    r = RS.get_roster(db, roster_id)
    ctx = build_context(db, r.year, r.month)
    if process_id not in ctx.procs:
        raise HTTPException(404, "process not found")
    cells, locked = load_cells(db, r, ctx)
    return suggest_for_gap(ctx, cells, set(locked), date, process_id)


# ------------------------------------------------------------------ handle a change
@router.post("/rosters/{roster_id}/impact")
def impact(roster_id: int, body: S.ImpactIn, db: Session = Depends(get_db)):
    """Dry-run: what happens to coverage if this employee becomes unavailable? Nothing is saved."""
    r = RS.get_roster(db, roster_id)
    ctx = build_context(db, r.year, r.month)
    if body.employee_id not in ctx.emps:
        raise HTTPException(404, "employee not found")
    dates = sorted({d for d in body.dates if d in ctx.days})
    if not dates:
        raise HTTPException(422, "no dates inside the roster month")
    cells, locked = load_cells(db, r, ctx)
    return analyze_change(ctx, cells, locked, body.employee_id, dates, body.type,
                          time_limit=min(6.0, SOLVER_TIME_LIMIT_SECONDS), try_auto=body.try_auto)


@router.post("/rosters/{roster_id}/apply-change")
def apply_change(roster_id: int, body: S.ApplyChangeIn, db: Session = Depends(get_db)):
    """Manager ACCEPTS a change: leave is approved, cells updated, accepted fixes applied – all validated, all or nothing."""
    r = RS.get_roster(db, roster_id)
    result = RS.accept_change(db, r, body)
    return {**RS.roster_payload(db, r), "change_result": result}


# ------------------------------------------------------------------ publish / versions
@router.post("/rosters/{roster_id}/publish")
def publish(roster_id: int, body: S.PublishIn, db: Session = Depends(get_db)):
    r = RS.get_roster(db, roster_id)
    if r.status == "PUBLISHED":
        raise HTTPException(409, f"Already published as v{r.version}. Make a change first or unpublish.")
    ctx = build_context(db, r.year, r.month)
    cells, _ = load_cells(db, r, ctx)
    v = validate(ctx, cells)
    errs = v["summary"]["errors"]
    if errs and not body.force:
        raise HTTPException(409, {"message": f"{errs} unresolved mandatory error(s). Resolve them, or publish with an "
                                             f"explicit override and a written justification.", "errors": errs})
    if errs and len((body.note or "").strip()) < 5:
        raise HTTPException(422, "An override needs a written justification (min 5 characters).")
    actor = current_actor.get()
    r.version = (r.version or 0) + 1
    r.status, r.published_at = "PUBLISHED", datetime.utcnow()
    db.add(M.RosterVersion(roster_id=r.id, version=r.version, published_by=actor, note=body.note,
                           errors=errs, warnings=v["summary"]["warnings"], coverage_pct=v["summary"]["coverage_pct"],
                           override=bool(errs), snapshot=RS.grid_of(cells)))
    RS.log(db, "publish", f"Roster {r.year}-{r.month:02d} PUBLISHED as v{r.version}"
           + (f" with OVERRIDE of {errs} unresolved error(s): {body.note}" if errs else
              f" (validated: 0 errors, coverage {v['summary']['coverage_pct']}%)."), r.id,
           {"version": r.version, "override": bool(errs)})
    db.commit()
    return RS.roster_payload(db, r)


@router.post("/rosters/{roster_id}/unpublish")
def unpublish(roster_id: int, db: Session = Depends(get_db)):
    r = RS.get_roster(db, roster_id)
    r.status, r.published_at = "DRAFT", None
    RS.log(db, "publish", f"Roster {r.year}-{r.month:02d} (v{r.version}) moved back to DRAFT.", r.id)
    db.commit()
    return RS.roster_payload(db, r)


@router.get("/rosters/{roster_id}/versions")
def versions(roster_id: int, db: Session = Depends(get_db)):
    RS.get_roster(db, roster_id)
    return [{"version": v.version, "published_at": v.published_at.isoformat() + "Z", "published_by": v.published_by,
             "note": v.note, "errors": v.errors, "warnings": v.warnings, "coverage_pct": v.coverage_pct,
             "override": v.override}
            for v in db.scalars(select(M.RosterVersion).where(M.RosterVersion.roster_id == roster_id)
                                .order_by(M.RosterVersion.version.desc()))]


# ------------------------------------------------------------------ compare plans
@router.post("/rosters/compare")
def compare(body: S.CompareIn, db: Session = Depends(get_db)):
    """Solve alternative plans in memory (nothing saved), score them identically and return their schedules so the
    manager can select one (POST /rosters/adopt saves exactly the selected plan)."""
    ctx = build_context(db, body.year, body.month)
    existing = db.scalar(select(M.Roster).where(M.Roster.year == body.year, M.Roster.month == body.month))
    locked, plans = {}, []
    if existing:
        cur, locked = load_cells(db, existing, ctx)
        if all((e, d) in cur for e in ctx.emps for d in ctx.days):
            plans.append({"profile": "current", "label": "Current saved roster", **RS.plan_metrics(ctx, cur),
                          "grid": RS.grid_of(cur)})
    for prof in body.profiles:
        if prof not in solver.PROFILES or prof == "minimal_change":
            continue
        res = solver.generate(ctx, locked=locked, profile=prof, time_limit=min(8.0, SOLVER_TIME_LIMIT_SECONDS))
        plans.append({"profile": prof, "label": solver.PROFILE_LABELS[prof], **RS.plan_metrics(ctx, res.cells),
                      "grid": RS.grid_of(res.cells)})
    RS.log(db, "compare", f"Compared {len(plans)} plan(s) for {body.year}-{body.month:02d}: "
           + "; ".join(f"{p['label']} {p['coverage_pct']}% / {p['conflicts']} conflict(s)" for p in plans))
    db.commit()
    return {"plans": plans, "weekdays": WEEKDAYS, "locks_respected": len(locked)}


@router.post("/rosters/adopt")
def adopt(body: S.AdoptIn, db: Session = Depends(get_db)):
    r, changes, n = RS.adopt_plan(db, body.year, body.month, body.grid, body.label)
    return {**RS.roster_payload(db, r), "diff": {"kind": "adopt", "count": n, "changes": changes}}


# ------------------------------------------------------------------ export
@router.get("/rosters/{roster_id}/export.csv")
def export_csv(roster_id: int, layout: str = Query("wide", pattern="^(wide|long)$"), db: Session = Depends(get_db)):
    r = RS.get_roster(db, roster_id)
    ctx = build_context(db, r.year, r.month)
    cells, locked = load_cells(db, r, ctx)
    pods = {k: v["name"] for k, v in ctx.pods.items()}
    leads = {k: ctx.emps[v["lead_id"]].name if v["lead_id"] in ctx.emps else "" for k, v in ctx.pods.items()}
    code = {"WORK": "W", "OFF": "WO", "HOL": "PH", "LEAVE": "L", "COMP": "CO"}
    word = {"WORK": "Working", "OFF": "Weekly off", "HOL": "Public holiday", "LEAVE": "Leave", "COMP": "Comp-off"}
    buf = io.StringIO()
    wr = csv.writer(buf)
    if layout == "long":
        wr.writerow(["Employee", "Pod", "Pod lead", "Brand", "Process", "Assignment role", "Date", "Weekday",
                     "Public holiday", "Status", "Manually locked", "Process operates that day"])
        for e in ctx.emps.values():
            rows = [(ctx.brands[ctx.brand_of(p)]["name"], ctx.procs[p].name, role, p) for p, role in ctx.emp_procs[e.id]] \
                or [("", "", "", None)]
            for brand, proc, role, pid in sorted(rows):
                for d in ctx.days:
                    wr.writerow([e.name, pods.get(e.pod_id, ""), leads.get(e.pod_id, ""), brand, proc, role,
                                 d.isoformat(), WEEKDAYS[d.weekday()], ctx.holidays.get(d, ""),
                                 word.get(cells.get((e.id, d), "OFF")), "yes" if (e.id, d) in locked else "",
                                 ("yes" if ctx.operates(pid, d) else "no") if pid else ""])
    else:
        wr.writerow(["Employee", "Pod", "Pod lead", "Brands", "Processes"] + [f"{d.day} {WEEKDAYS[d.weekday()]}" for d in ctx.days]
                    + ["Working days", "Weekly offs", "Leave", "Comp-off"])
        for e in ctx.emps.values():
            ps = ctx.emp_procs[e.id]
            brands = "; ".join(sorted({ctx.brands[ctx.brand_of(p)]["name"] for p, _ in ps})) or "—"
            procs = "; ".join(sorted({f"{ctx.brands[ctx.brand_of(p)]['name']}: {ctx.procs[p].name}" + (" (backup)" if ro == "BACKUP" else "")
                                      for p, ro in ps})) or "—"
            row = [code.get(cells.get((e.id, d), "OFF"), "?") for d in ctx.days]
            wr.writerow([e.name, pods.get(e.pod_id, ""), leads.get(e.pod_id, ""), brands, procs] + row
                        + [row.count("W"), row.count("WO"), row.count("L"), row.count("CO")])
        wr.writerow([])
        wr.writerow(["Legend: W=Working; WO=Weekly off; PH=Public holiday; L=Leave; CO=Comp-off"])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="roster-{r.year}-{r.month:02d}-{layout}-v{r.version}.csv"'})


# ------------------------------------------------------------------ activity / admin
@router.get("/activity")
def activity(limit: int = Query(100, le=500), kind: str | None = None, db: Session = Depends(get_db)):
    q = select(M.ActivityLog).order_by(M.ActivityLog.id.desc()).limit(limit)
    if kind:
        q = select(M.ActivityLog).where(M.ActivityLog.kind == kind).order_by(M.ActivityLog.id.desc()).limit(limit)
    return [{"id": a.id, "ts": a.ts.isoformat() + "Z", "kind": a.kind, "message": a.message, "roster_id": a.roster_id,
             "actor": (a.payload or {}).get("actor"), "employees": (a.payload or {}).get("employees", [])}
            for a in db.scalars(q)]


@router.post("/admin/reseed")
def reseed(db: Session = Depends(get_db)):
    """Wipe everything and reload the sample dataset (handy for demos)."""
    from ..db import Base, engine
    from ..seed import seed
    db.close()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        return seed(s)