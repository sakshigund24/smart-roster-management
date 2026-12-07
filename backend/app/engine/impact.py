"""What-if analysis: 'what happens if X becomes unavailable on these days?' (nothing is saved)."""
from __future__ import annotations

from datetime import date

from .context import Ctx, WORK, LEAVE, COMP, OFF
from .repair import repair, diff_cells, describe_changes
from .suggest import suggest_for_gap
from .validator import validate, fmt


def analyze_change(ctx: Ctx, cells: dict, locked: dict, employee_id: int, dates: list,
                   kind: str = "LEAVE", time_limit: float = 6.0, try_auto: bool = True) -> dict:
    e = ctx.emps[employee_id]
    status = COMP if kind == "COMP_OFF" else LEAVE
    before = validate(ctx, cells)

    ctx2 = ctx.fork()
    cells2 = dict(cells)
    for d in dates:
        ctx2.add_leave(employee_id, d, kind, "APPROVED")
        cells2[employee_id, d] = status
    after = validate(ctx2, cells2)

    before_keys = {i.key for i in before["issues"]}
    after_keys = {i.key for i in after["issues"]}
    new = [i for i in after["issues"] if i.key not in before_keys]
    resolved = [i for i in before["issues"] if i.key not in after_keys]
    new_gaps = [i for i in new if i.code in ("NO_COVERAGE", "UNDERSTAFFED")]

    # step 2 of the workflow: which brands / processes does this person carry on those days?
    affected = []
    for pid, role in ctx.emp_procs[employee_id]:
        need = [d for d in dates if ctx.required(pid, d) > 0]
        if not need:
            continue
        team = [(ctx.emps[x].name, r) for x, r in ctx.proc_emps[pid] if x != employee_id]
        affected.append({"process_id": pid, "brand": ctx.brands[ctx.brand_of(pid)]["name"],
                         "process": ctx.procs[pid].name, "role": role, "dates": [d.isoformat() for d in need],
                         "sole_resource": not team,
                         "other_team": [f"{n}{' (backup)' if r == 'BACKUP' else ''}" for n, r in team]})

    locked_set = set(locked)
    gaps = []
    for gi in new_gaps[:12]:
        gaps.append({"issue": gi.to_dict(), **suggest_for_gap(ctx2, cells2, locked_set, date.fromisoformat(gi.date), gi.process_id)})

    auto = None
    if try_auto and new_gaps:
        lk = {k: v for k, v in locked.items() if not (k[0] == employee_id and k[1] in dates)}
        rep = repair(ctx2, cells2, lk, {employee_id}, set(dates), target_errors=before["summary"]["errors"],
                     time_limit=time_limit)
        val = rep["validation"]
        auto = {
            "status": val["summary"]["status"], "scope": rep["scope"],
            "scope_employees": rep["scope_employees"], "scope_weeks": rep["scope_weeks"],
            "remaining_gaps": val["summary"]["coverage_gaps"],
            "remaining_errors": val["summary"]["errors"],
            "resolves_all": val["summary"]["errors"] <= before["summary"]["errors"],
            "changes": describe_changes(ctx, [x for x in rep["diffs"] if not (x[0][0] == employee_id and x[0][1] in dates)]),
            "remaining_issues": [i.to_dict() for i in val["issues"] if i.code in ("NO_COVERAGE", "UNDERSTAFFED")],
        }

    brands_hit = sorted({ctx.brands[g.brand_id]["name"] for g in new_gaps})
    headline = (f"{e.name} unavailable on {', '.join(fmt(d) for d in dates)}: "
                + (f"{len(new_gaps)} new coverage gap(s) across {len(brands_hit)} brand(s) ({', '.join(brands_hit)})."
                   if new_gaps else "the remaining team can maintain all required coverage."))
    return {
        "headline": headline, "employee": {"id": e.id, "name": e.name},
        "dates": [d.isoformat() for d in dates],
        "before": before["summary"], "after": after["summary"],
        "affected": affected,
        "new_issues": [i.to_dict() for i in new], "resolved_issues": [i.to_dict() for i in resolved],
        "gaps": gaps, "auto_plan": auto,
    }