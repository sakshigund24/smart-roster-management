"""DB rows -> engine context, and roster rows <-> cell dictionaries."""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as M
from .context import (AssignD, Ctx, EmpD, LeaveD, OverrideD, ProcD, WORK)


def build_context(db: Session, year: int, month: int) -> Ctx:
    emps = {e.id: EmpD(e.id, e.name, e.pod_id, e.weekly_offs, e.max_consecutive_days, e.fixed_off_weekday,
                       list(e.preferred_off_weekdays or []), e.max_concurrent_brands, e.shift_start, e.shift_end)
            for e in db.scalars(select(M.Employee).where(M.Employee.is_active.is_(True))).all()}
    brands = {b.id: {"name": b.name, "pod_id": b.pod_id}
              for b in db.scalars(select(M.Brand).where(M.Brand.is_active.is_(True))).all()}
    procs = {p.id: ProcD(p.id, p.brand_id, p.name, p.calendar_type, set(p.operating_weekdays or []),
                         p.operates_on_holidays, p.min_coverage, p.shift_start, p.shift_end)
             for p in db.scalars(select(M.Process).where(M.Process.is_active.is_(True))).all()
             if p.brand_id in brands}
    pods = {p.id: {"name": p.name, "lead_id": p.lead_id} for p in db.scalars(select(M.Pod)).all()}
    assigns = [AssignD(a.employee_id, a.process_id, a.role, a.allocation_pct)
               for a in db.scalars(select(M.Assignment)).all()]
    ctx = Ctx(year=year, month=month, emps=emps, procs=procs, brands=brands, pods=pods, assigns=assigns,
              holidays={}, leaves={}, overrides=[])
    first, last = ctx.days[0], ctx.days[-1]
    ctx.holidays = {h.date: h.name for h in db.scalars(
        select(M.Holiday).where(M.Holiday.date >= first, M.Holiday.date <= last)).all()}
    ctx.leaves = {(l.employee_id, l.date): LeaveD(l.type, l.status) for l in db.scalars(
        select(M.Leave).where(M.Leave.date >= first, M.Leave.date <= last,
                              M.Leave.status != "REJECTED")).all()}
    ctx.overrides = [OverrideD(o.process_id, o.weekday, o.on_date, o.min_staff)
                     for o in db.scalars(select(M.CoverageOverride)).all()]
    ctx._index()
    return ctx


def load_cells(db: Session, roster: M.Roster, ctx: Ctx):
    cells, locked = {}, {}
    for r in db.scalars(select(M.RosterEntry).where(M.RosterEntry.roster_id == roster.id)).all():
        if r.employee_id in ctx.emps:
            cells[r.employee_id, r.date] = r.status
            if r.locked:
                locked[r.employee_id, r.date] = r.status
    # employees added after the roster was generated simply have no cells yet -> treated as OFF
    return cells, locked
