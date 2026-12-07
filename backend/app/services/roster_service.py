"""Glue between the database and the pure engine."""
from __future__ import annotations

import math
import secrets
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import models as M
from ..actor import current_actor
from ..config import SOLVER_TIME_LIMIT_SECONDS
from ..engine import solver
from ..engine.context import ALL_STATUSES, WORK, OFF, WEEKDAYS, AssignD
from ..engine.impact import analyze_change  # noqa: F401  (re-exported for routers)
from ..engine.loader import build_context, load_cells
from ..engine.repair import repair, diff_cells, describe_changes
from ..engine.validator import validate, CATEGORY_LABELS

MAX_DIFF = 400


# ------------------------------------------------------------------------------------------ helpers
def log(db: Session, kind: str, message: str, roster_id: int | None = None, payload: dict | None = None):
    p = dict(payload or {})
    p.setdefault("actor", current_actor.get())
    db.add(M.ActivityLog(ts=datetime.utcnow(), kind=kind, message=message, roster_id=roster_id, payload=p))


def get_roster(db: Session, roster_id: int) -> M.Roster:
    r = db.get(M.Roster, roster_id)
    if not r:
        raise HTTPException(404, "Roster not found")
    return r


def save_cells(db: Session, roster: M.Roster, cells: dict, locked: dict):
    db.execute(delete(M.RosterEntry).where(M.RosterEntry.roster_id == roster.id))
    db.add_all([M.RosterEntry(roster_id=roster.id, employee_id=e, date=d, status=s,
                              locked=(e, d) in locked) for (e, d), s in cells.items()])


def write_cells(db: Session, roster: M.Roster, new_cells: dict, lock_updates: dict | None = None):
    """Update only the cells that differ (keeps locks of untouched cells)."""
    lock_updates = lock_updates or {}
    rows = {(r.employee_id, r.date): r for r in db.scalars(
        select(M.RosterEntry).where(M.RosterEntry.roster_id == roster.id))}
    for k, status in new_cells.items():
        row = rows.get(k)
        if row is None:
            db.add(M.RosterEntry(roster_id=roster.id, employee_id=k[0], date=k[1], status=status,
                                 locked=bool(lock_updates.get(k))))
        else:
            if row.status != status:
                row.status = status
            if k in lock_updates:
                row.locked = bool(lock_updates[k])


def _names(ctx, diffs, n=3):
    out = [f"{ctx.emps[k[0]].name} {k[1]:%d %b} {f or '∅'}→{t}" for k, f, t in diffs[:n]]
    return ", ".join(out) + (f" … (+{len(diffs) - n} more)" if len(diffs) > n else "")


def infeasible_groups(ctx, issues) -> list:
    """Human readable list of the mandatory requirements that cannot be met (shown when status = INFEASIBLE)."""
    groups: dict = {}
    for i in issues:
        if i.severity != "error":
            continue
        if i.code in ("NO_COVERAGE", "UNDERSTAFFED"):
            g = groups.setdefault(("cov", i.process_id), {
                "type": "coverage", "title": ctx.proc_label(i.process_id), "dates": [],
                "reason": next((c["text"] for c in i.details.get("causes", []) if c["status"] not in ("COVERING",)), i.message)})
            g["dates"].append(i.date)
        else:
            g = groups.setdefault((i.code, i.employee_id), {
                "type": i.code.lower(), "title": i.title, "dates": [], "reason": i.message})
            if i.date:
                g["dates"].append(i.date)
    return list(groups.values())


def roster_payload(db: Session, roster: M.Roster) -> dict:
    ctx = build_context(db, roster.year, roster.month)
    cells, locked = load_cells(db, roster, ctx)
    v = validate(ctx, cells)
    grid: dict = {}
    for (e, d), s in cells.items():
        grid.setdefault(e, {})[d.isoformat()] = s
    last_cfg = db.scalar(select(M.ActivityLog.ts).where(M.ActivityLog.kind.in_(("config", "leave")))
                         .order_by(M.ActivityLog.ts.desc()).limit(1))
    meta = dict(roster.meta or {})
    meta["engine_status"] = meta.get("engine_status") or roster.solver_status
    return {
        "roster": {"id": roster.id, "year": roster.year, "month": roster.month, "status": roster.status,
                   # derived from the actual validation result, NOT the raw solver label
                   "solver_status": v["summary"]["status"], "profile": roster.profile, "meta": meta,
                   "version": roster.version or 0,
                   "generated_at": roster.generated_at.isoformat() + "Z",
                   "published_at": roster.published_at.isoformat() + "Z" if roster.published_at else None,
                   "stale": bool(last_cfg and last_cfg > roster.generated_at)},
        "days": [{"date": d.isoformat(), "weekday": d.weekday(), "label": WEEKDAYS[d.weekday()],
                  "holiday": ctx.holidays.get(d)} for d in ctx.days],
        "grid": grid,
        "locked": [[e, d.isoformat()] for (e, d) in locked],
        "leaves": [{"employee_id": e, "date": d.isoformat(), "type": l.type, "status": l.status}
                   for (e, d), l in ctx.leaves.items()],
        "issues": [i.to_dict() for i in v["issues"]],
        "categories": CATEGORY_LABELS,
        "infeasible": infeasible_groups(ctx, v["issues"]) if v["summary"]["status"] == "INFEASIBLE" else [],
        "coverage": {str(p): days for p, days in v["coverage"].items()},
        "stats": {str(e): s for e, s in v["stats"].items()},
        "summary": v["summary"],
        "totals": {"employees": len(ctx.emps), "brands": len(ctx.brands), "processes": len(ctx.procs)},
    }


# ------------------------------------------------------------------------------------------ generation
def generate_roster(db: Session, year: int, month: int, profile: str = "balanced", keep_locks: bool = True,
                    time_limit: float | None = None, vary: bool = False):
    """Full CP-SAT generation from the database. Returns (roster, changes_vs_previous)."""
    if not 1 <= month <= 12:
        raise HTTPException(422, "month must be 1-12")
    if profile not in solver.PROFILES:
        raise HTTPException(422, f"unknown profile {profile}")
    ctx = build_context(db, year, month)
    if not ctx.emps:
        raise HTTPException(422, "No active employees – add employees in Setup first")
    roster = db.scalar(select(M.Roster).where(M.Roster.year == year, M.Roster.month == month))
    old_cells, locked, was_published = {}, {}, False
    if roster:
        was_published = roster.status == "PUBLISHED"
        old_cells, locked_old = load_cells(db, roster, ctx)
        locked = locked_old if keep_locks else {}
    res = solver.generate(ctx, locked=locked, profile=profile, time_limit=time_limit or SOLVER_TIME_LIMIT_SECONDS,
                          seed=secrets.randbelow(10**6) if vary else 7)
    if roster is None:
        roster = M.Roster(year=year, month=month)
        db.add(roster)
        db.flush()
    v = validate(ctx, res.cells)
    roster.status, roster.published_at = "DRAFT", None
    roster.generated_at = datetime.utcnow()
    roster.solver_status = v["summary"]["status"]
    roster.profile = profile
    roster.meta = {"objective": res.objective, "solve_seconds": round(res.wall_time, 2), "notes": res.notes,
                   "engine_status": res.status}
    changes = diff_cells(old_cells, res.cells) if old_cells else []
    save_cells(db, roster, res.cells, locked)
    verb = "regenerated" if old_cells else "generated"
    s = v["summary"]
    log(db, "generate",
        f"Roster {year}-{month:02d} {verb} ({profile}{', varied' if vary else ''}): status {s['status']}, "
        f"{s['errors']} error(s), {s['warnings']} warning(s), coverage {s['coverage_pct']}% "
        f"({s['uncovered_slots']} uncovered slot(s)); {len(changes)} cell(s) changed vs previous; "
        f"{len(locked)} manual lock(s) kept." + (" Published roster reverted to draft." if was_published else ""),
        roster.id, {"changes": len(changes), "locks_kept": len(locked)})
    db.commit()
    return roster, describe_changes(ctx, changes)[:MAX_DIFF], len(changes)


def minimal_change(db: Session, roster: M.Roster):
    """Repair the existing roster touching as little as possible.

    1. cells that contradict newly approved leave are corrected (forced changes);
    2. anything still broken (coverage gaps, rest-rule violations, new employees) is re-solved ONLY for the
       affected people/weeks, everything else (incl. all weekly offs and manual locks) is frozen;
    3. the scope widens only if the narrow scope cannot fix the problem.
    """
    ctx = build_context(db, roster.year, roster.month)
    cells0, locked = load_cells(db, roster, ctx)
    work = dict(cells0)
    locked = dict(locked)
    seeds_e: set = set()
    seeds_d: set = set()
    forced = 0
    for e in ctx.emps:
        for d in ctx.days:
            if (e, d) not in work:                       # new employee / new day
                work[e, d] = OFF
                seeds_e.add(e)
                seeds_d.add(d)
            elif work[e, d] == WORK and ctx.approved_leave(e, d):
                work[e, d] = ctx.approved_leave(e, d).cell_status
                locked.pop((e, d), None)
                forced += 1
    v = validate(ctx, work, include_config=False)
    for i in v["issues"]:
        if i.severity != "error":
            continue
        if i.process_id:
            seeds_e |= {x for x, _ in ctx.proc_emps.get(i.process_id, [])}
        if i.employee_id:
            seeds_e.add(i.employee_id)
        if i.date:
            seeds_d.add(date.fromisoformat(i.date))
        for ds in i.details.get("worked", []) + i.details.get("dates", []):
            seeds_d.add(date.fromisoformat(ds))
    info = {"forced": forced, "scope": None, "scope_employees": 0}
    final = work
    if seeds_e:
        rep = repair(ctx, work, locked, seeds_e, seeds_d or set(ctx.days), target_errors=0, time_limit=6.0)
        # only accept the repair if it did not make things worse
        if rep["validation"]["summary"]["errors"] <= v["summary"]["errors"]:
            final = rep["cells"]
            info.update(scope=rep["scope"], scope_employees=rep["scope_employees"])
    changes = [(k, cells0.get(k), s) for k, s in final.items() if cells0.get(k) != s]
    write_cells(db, roster, final, {k: False for k in set(cells0) if cells0.get(k) == WORK and ctx.approved_leave(*k)})
    was_published = roster.status == "PUBLISHED"
    roster.generated_at = datetime.utcnow()
    roster.profile = "minimal_change"
    vf = validate(ctx, final)
    roster.solver_status = vf["summary"]["status"]
    if was_published and changes:
        roster.status, roster.published_at = "DRAFT", None
    s = vf["summary"]
    log(db, "minimal", (f"Minimal-change update of {roster.year}-{roster.month:02d}: {len(changes)} cell(s) changed"
                        + (f" ({info['scope']})" if info["scope"] else " – roster was already valid for the new inputs")
                        + f"; errors {v['summary']['errors']}→{s['errors']}, coverage {s['coverage_pct']}%. "
                        + (_names(ctx, changes) if changes else "")), roster.id,
        {"changes": len(changes), "scope": info["scope"]})
    if was_published and changes:
        log(db, "notification", f"PUBLISHED roster {roster.year}-{roster.month:02d} modified by minimal-change update – "
            f"{len(changes)} cell(s); reverted to draft, notify pod leads.", roster.id)
    db.commit()
    return roster, describe_changes(ctx, changes)[:MAX_DIFF], len(changes), info


# ------------------------------------------------------------------------------------------ plans
def plan_metrics(ctx, cells) -> dict:
    v = validate(ctx, cells)
    st = v["stats"]
    works = [s["WORK"] for s in st.values()] or [0]
    avg = sum(works) / len(works)
    sd = math.sqrt(sum((x - avg) ** 2 for x in works) / len(works))
    off_by_wd = [0] * 7
    per_emp_off = []
    for e in ctx.emps:
        n = 0
        for d in ctx.days:
            if cells.get((e, d)) == OFF and ctx.workable(e, d):
                off_by_wd[d.weekday()] += 1
                n += 1
        per_emp_off.append(n)
    sp = [s["special_worked"] for s in st.values()] or [0]
    s = v["summary"]
    return {"status": s["status"], "coverage_pct": s["coverage_pct"], "required_slots": s["required_slots"],
            "covered_slots": s["covered_slots"], "uncovered_slots": s["uncovered_slots"],
            "conflicts": s["errors"], "warnings": s["warnings"], "preference_violations": s["preference_violations"],
            "weekly_off_by_weekday": off_by_wd, "weekly_off_peak_day": max(off_by_wd),
            "offs_per_employee": {"min": min(per_emp_off), "max": max(per_emp_off)} if per_emp_off else {"min": 0, "max": 0},
            "workload": {"min": min(works), "avg": round(avg, 1), "max": max(works), "stdev": round(sd, 2)},
            "sunday_holiday_max": max(sp), "sunday_holiday_spread": max(sp) - min(sp)}


def grid_of(cells) -> dict:
    g: dict = {}
    for (e, d), s in cells.items():
        g.setdefault(str(e), {})[d.isoformat()] = s
    return g


def adopt_plan(db: Session, year: int, month: int, grid: dict, label: str) -> M.Roster:
    ctx = build_context(db, year, month)
    cells = {}
    for es, days_ in grid.items():
        if int(es) not in ctx.emps:
            continue
        for ds, st in days_.items():
            if st not in ALL_STATUSES:
                raise HTTPException(422, f"invalid status {st}")
            cells[int(es), date.fromisoformat(ds)] = st
    missing = [(e, d) for e in ctx.emps for d in ctx.days if (e, d) not in cells]
    if missing:
        raise HTTPException(422, "plan does not cover every employee/day of the month – regenerate the comparison")
    roster = db.scalar(select(M.Roster).where(M.Roster.year == year, M.Roster.month == month))
    old, locked = ({}, {})
    if roster:
        old, locked = load_cells(db, roster, ctx)
        for k, st in locked.items():            # manager locks always win
            cells[k] = st
    else:
        roster = M.Roster(year=year, month=month)
        db.add(roster)
        db.flush()
    v = validate(ctx, cells)
    roster.status, roster.published_at = "DRAFT", None
    roster.generated_at = datetime.utcnow()
    roster.profile = label
    roster.solver_status = v["summary"]["status"]
    roster.meta = {**(roster.meta or {}), "adopted_plan": label}
    changes = diff_cells(old, cells) if old else []
    save_cells(db, roster, cells, locked)
    log(db, "generate", f"Plan '{label}' selected for {year}-{month:02d}: status {v['summary']['status']}, "
        f"coverage {v['summary']['coverage_pct']}%, {len(changes)} cell(s) changed.", roster.id,
        {"plan": label, "changes": len(changes)})
    db.commit()
    return roster, describe_changes(ctx, changes)[:MAX_DIFF], len(changes)


# ------------------------------------------------------------------------------------------ editing
def apply_edits(db: Session, roster: M.Roster, edits: list, dry_run: bool, add_assignment=None,
                guard: bool = False, source: str = "manual", note: str | None = None) -> dict:
    ctx = build_context(db, roster.year, roster.month)
    cells, locked = load_cells(db, roster, ctx)
    before = validate(ctx, cells)
    new_cells, new_locked = dict(cells), dict(locked)
    ctx_after = ctx
    if add_assignment:
        ctx_after = ctx.fork()
        ctx_after.add_assignment(AssignD(add_assignment.employee_id, add_assignment.process_id,
                                         add_assignment.role, add_assignment.allocation_pct))
    for ed in edits:
        if ed.status not in ALL_STATUSES:
            raise HTTPException(422, f"status must be one of {ALL_STATUSES}")
        if ed.employee_id not in ctx.emps or ed.date not in ctx.days:
            raise HTTPException(422, "unknown employee or date outside the roster month")
        new_cells[ed.employee_id, ed.date] = ed.status
        if ed.lock:
            new_locked[ed.employee_id, ed.date] = ed.status
        else:
            new_locked.pop((ed.employee_id, ed.date), None)
    after = validate(ctx_after, new_cells)
    bk = {i.key for i in before["issues"]}
    ak = {i.key for i in after["issues"]}
    new_issues = [i for i in after["issues"] if i.key not in bk]
    result = {
        "applied": not dry_run,
        "new_issues": [i.to_dict() for i in new_issues],
        "resolved_issues": [i.to_dict() for i in before["issues"] if i.key not in ak],
        "before": before["summary"], "after": after["summary"],
        "creates_gap": any(i.code in ("NO_COVERAGE", "UNDERSTAFFED") for i in new_issues),
    }
    if guard and any(i.severity == "error" for i in new_issues):
        raise HTTPException(409, {"message": "Blocked: this change would create a new mandatory conflict.",
                                  "new_issues": [i.title for i in new_issues if i.severity == "error"]})
    if dry_run:
        return result
    if add_assignment:
        exists = db.scalar(select(M.Assignment).where(M.Assignment.employee_id == add_assignment.employee_id,
                                                      M.Assignment.process_id == add_assignment.process_id))
        if not exists:
            db.add(M.Assignment(**add_assignment.model_dump()))
    for ed in edits:
        row = db.scalar(select(M.RosterEntry).where(
            M.RosterEntry.roster_id == roster.id, M.RosterEntry.employee_id == ed.employee_id,
            M.RosterEntry.date == ed.date))
        if row is None:
            row = M.RosterEntry(roster_id=roster.id, employee_id=ed.employee_id, date=ed.date, status=ed.status)
            db.add(row)
        row.status, row.locked = ed.status, bool(ed.lock)
    names = ", ".join(f"{ctx.emps[e.employee_id].name} {e.date:%d %b} {cells.get((e.employee_id, e.date), '∅')}→{e.status}"
                      f"{' 🔒' if e.lock else ''}" for e in edits[:4])
    tail = (f" (+{len(edits) - 4} more)" if len(edits) > 4 else "")
    extra = (f" Added {ctx.emps[add_assignment.employee_id].name} as {add_assignment.role} on "
             f"{ctx.proc_label(add_assignment.process_id)}." if add_assignment else "")
    msg = (f"{names}{tail}.{extra} Errors {before['summary']['errors']}→{after['summary']['errors']}, "
           f"coverage {before['summary']['coverage_pct']}%→{after['summary']['coverage_pct']}%.")
    kind = {"resolution": "resolution", "change": "change"}.get(source, "edit")
    prefix = {"resolution": "Conflict resolution applied: ", "change": "Change applied: "}.get(source, "Manual edit: ")
    log(db, kind, prefix + (note + " – " if note else "") + msg, roster.id,
        {"employees": sorted({ctx.emps[e.employee_id].name for e in edits}), "source": source})
    if roster.status == "PUBLISHED":
        roster.status, roster.published_at = "DRAFT", None
        log(db, "notification", f"PUBLISHED roster {roster.year}-{roster.month:02d} was changed and moved back to draft – "
            f"notify pod leads and re-publish. {msg}", roster.id)
    roster.solver_status = after["summary"]["status"]
    db.commit()
    return result


def record_leave(db: Session, ctx, employee_id: int, dates: list, typ: str, reason: str | None):
    for d in dates:
        lv = db.scalar(select(M.Leave).where(M.Leave.employee_id == employee_id, M.Leave.date == d))
        if lv:
            lv.type, lv.status = typ, "APPROVED"
            if reason:
                lv.reason = reason
        else:
            db.add(M.Leave(employee_id=employee_id, date=d, type=typ, status="APPROVED",
                           reason=reason or "Raised via Handle a change"))
    db.flush()
    ds = ", ".join(f"{d:%d %b}" for d in dates)
    log(db, "leave", f"{typ.replace('_', ' ').title()} approved for {ctx.emps[employee_id].name}: {ds}"
        + (f" ({reason})" if reason else ""), None, {"employees": [ctx.emps[employee_id].name]})


def accept_change(db: Session, roster: M.Roster, body) -> dict:
    """Atomic: approve the leave → mark the absentee's cells → apply the accepted fixes → validate → save."""
    ctx = build_context(db, roster.year, roster.month)
    if body.employee_id not in ctx.emps:
        raise HTTPException(404, "employee not found")
    dates = sorted({d for d in body.dates if d in ctx.days})
    if not dates:
        raise HTTPException(422, "no dates inside the roster month")
    cells, locked = load_cells(db, roster, ctx)
    status = "COMP" if body.type == "COMP_OFF" else "LEAVE"
    name = ctx.emps[body.employee_id].name

    prev_errors = validate(ctx, cells)["summary"]["errors"]
    record_leave(db, ctx, body.employee_id, dates, body.type, body.reason)
    ctx2 = build_context(db, roster.year, roster.month)
    cells2 = dict(cells)
    for d in dates:
        cells2[body.employee_id, d] = status
        locked.pop((body.employee_id, d), None)
    base = validate(ctx2, cells2)

    final, lock_updates, scope = dict(cells2), {(body.employee_id, d): False for d in dates}, None
    add_assign = []
    if body.mode == "auto_resolve" and not body.changes:
        lk = {k: v for k, v in locked.items()}
        rep = repair(ctx2, cells2, lk, {body.employee_id}, set(dates),
                     target_errors=prev_errors, time_limit=6.0)
        if rep["validation"]["summary"]["errors"] <= base["summary"]["errors"]:
            final, scope = rep["cells"], rep["scope"]
    for ch in body.changes:
        if ch.status not in ALL_STATUSES or ch.employee_id not in ctx.emps or ch.date not in ctx.days:
            db.rollback()
            raise HTTPException(422, "invalid change in plan")
        final[ch.employee_id, ch.date] = ch.status
        lock_updates[ch.employee_id, ch.date] = True
    ctx3 = ctx2
    if body.add_assignments:
        ctx3 = ctx2.fork()
        for a in body.add_assignments:
            ctx3.add_assignment(AssignD(a.employee_id, a.process_id, a.role, a.allocation_pct))
    after = validate(ctx3, final)
    bk = {i.key for i in base["issues"]}
    new_err = [i for i in after["issues"] if i.key not in bk and i.severity == "error"]
    if new_err and not body.force:
        db.rollback()
        raise HTTPException(409, {"message": "Blocked: the proposed changes would create a new mandatory conflict.",
                                  "new_issues": [i.title for i in new_err]})
    for a in body.add_assignments:
        if not db.scalar(select(M.Assignment).where(M.Assignment.employee_id == a.employee_id,
                                                    M.Assignment.process_id == a.process_id)):
            db.add(M.Assignment(**a.model_dump()))
    write_cells(db, roster, final, lock_updates)
    diffs = [(k, cells.get(k), s) for k, s in final.items() if cells.get(k) != s
             and not (k[0] == body.employee_id and k[1] in dates)]
    ds = ", ".join(f"{d:%d %b}" for d in dates)
    s = after["summary"]
    log(db, "change", f"{name} unavailable {ds} ({body.type}): coverage gaps {base['summary']['coverage_gaps']}→{s['coverage_gaps']}, "
        f"{len(diffs)} other cell(s) changed" + (f" ({scope})" if scope else "") + ". "
        + (_names(ctx, diffs) if diffs else "Gaps flagged, nobody else rescheduled."), roster.id,
        {"employees": [name] + sorted({ctx.emps[k[0]].name for k, _, _ in diffs}), "changes": len(diffs)})
    if roster.status == "PUBLISHED":
        roster.status, roster.published_at = "DRAFT", None
        log(db, "notification", f"PUBLISHED roster {roster.year}-{roster.month:02d} changed because of {name}'s absence "
            f"({len(diffs)} other cell(s)) – moved back to draft; notify pod leads.", roster.id)
    roster.solver_status = s["status"]
    roster.generated_at = datetime.utcnow()          # roster now reflects the newly approved leave
    db.commit()
    return {"changes": describe_changes(ctx, diffs), "scope": scope, "before": base["summary"], "after": s}