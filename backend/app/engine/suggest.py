"""Resolution suggestions for a coverage gap.

For a gap (process P on day D) we look for people who could cover it and test every option against
the SAME validator used for the roster itself:

  ADD_WORK    candidate is off on D → make them work (only if weekly-off / consecutive rules stay intact)
  SWAP_OFF    candidate would exceed their weekly off → move their off to another day of that week on which
              they are not needed (no new gap)
  +ASSIGN     candidate is in the same pod but not assigned to P → needs a BACKUP assignment

The full roster is re-validated with the change applied, so each option reports its real impact
(errors before/after, new/resolved issues). Options that would create ANOTHER coverage conflict or break a
mandatory rule are never offered as applicable – they are returned in `unsafe` with the reason, and options
that cannot work at all are returned in `rejected`.
"""
from __future__ import annotations

from datetime import date

from .allocation import allocate_day, day_shortfall
from .context import Ctx, AssignD, WORK, OFF, HOL, WEEKDAYS
from .validator import employee_rule_issues, fmt, validate

MAX_EVALUATED = 12


def _working(ctx, cells, d):
    return frozenset(e for e in ctx.emps if cells.get((e, d)) == WORK)


def _rule_keys(ctx, eid, cells):
    return {(i.code, i.date) for i in employee_rule_issues(ctx, eid, cells)
            if i.code in ("WEEKLY_OFF_VIOLATION", "MAX_CONSECUTIVE_DAYS", "WORK_ON_LEAVE", "FIXED_OFF_VIOLATION")}


def _week_load(ctx, cells, eid, d):
    block = ctx.weeks[ctx.week_of[d]]
    return sum(1 for x in block if cells.get((eid, x)) == WORK), len(block)


def suggest_for_gap(ctx: Ctx, cells: dict, locked: set, d: date, pid: int, limit: int = 6) -> dict:
    base_alloc = allocate_day(ctx, d, _working(ctx, cells, d)).get(pid)
    if base_alloc is None or base_alloc.shortfall == 0:
        return {"suggestions": [], "unsafe": [], "rejected": [], "gap": None}

    p = ctx.procs[pid]
    brand = ctx.brands[p.brand_id]
    assigned = dict(ctx.proc_emps[pid])
    pods = {ctx.emps[e].pod_id for e in assigned} | {brand["pod_id"]}
    pods.discard(None)

    base = validate(ctx, cells, include_config=False)
    base_keys = {i.key for i in base["issues"]}

    gap = {"process_id": pid, "process": ctx.proc_label(pid), "date": d.isoformat(),
           "required": base_alloc.required, "covered": base_alloc.covered,
           "unavailable_assigned": [
               {"employee_id": e, "name": ctx.emps[e].name, "role": r, "status": cells.get((e, d), OFF)}
               for e, r in ctx.proc_emps[pid] if cells.get((e, d)) != WORK]}

    busy = {x for pdd in allocate_day(ctx, d, _working(ctx, cells, d)).values() for x in pdd.employees}
    candidates, rejected = [], []
    for e in ctx.emps.values():
        role = assigned.get(e.id)
        if cells.get((e.id, d)) == WORK:
            # already working but not covering anything today (e.g. a pod lead) → can be cross-assigned
            if role is None and e.pod_id in pods and e.id not in busy:
                candidates.append((2, e.name, e, role))
            continue
        if role is None and e.pod_id not in pods:
            continue
        lv = ctx.approved_leave(e.id, d)
        if lv:
            rejected.append({"employee_id": e.id, "name": e.name,
                             "reason": f"on approved {lv.type.replace('_', ' ').lower()}"})
        elif e.fixed_off is not None and d.weekday() == e.fixed_off:
            rejected.append({"employee_id": e.id, "name": e.name, "reason": f"fixed weekly off on {WEEKDAYS[e.fixed_off]}"})
        elif (e.id, d) in locked:
            rejected.append({"employee_id": e.id, "name": e.name, "reason": "this day was set manually (locked)"})
        else:
            rank = 0 if role == "PRIMARY" else 1 if role == "BACKUP" else 2
            candidates.append((rank, e.name, e, role))
    candidates.sort(key=lambda t: (t[0], t[1]))

    safe, unsafe = [], []
    for kind_rank, _, e, role in candidates[:MAX_EVALUATED]:
        work_ctx, add_assignment = ctx, None
        if role is None:
            work_ctx = ctx.fork()
            work_ctx.add_assignment(AssignD(e.id, pid, "BACKUP", 100))
            add_assignment = {"employee_id": e.id, "process_id": pid, "role": "BACKUP", "allocation_pct": 25}

        before_rules = _rule_keys(ctx, e.id, cells)
        cur = cells.get((e.id, d), OFF)
        c1 = dict(cells)
        c1[e.id, d] = WORK
        option = None
        if cur == WORK:
            option = ("ASSIGN_ONLY", [], dict(cells))
        elif _rule_keys(work_ctx, e.id, c1) <= before_rules:
            option = ("ADD_WORK", [(e.id, d, cur, WORK)], c1)
        else:
            best = None
            for d2 in ctx.weeks[ctx.week_of[d]]:
                if d2 == d or cells.get((e.id, d2)) != WORK or (e.id, d2) in locked:
                    continue
                c2 = dict(c1)
                lbl = HOL if ctx.is_holiday(d2) else OFF
                c2[e.id, d2] = lbl
                if not (_rule_keys(work_ctx, e.id, c2) <= before_rules):
                    continue
                before2 = day_shortfall(work_ctx, d2, _working(ctx, cells, d2))
                after2 = day_shortfall(work_ctx, d2, _working(work_ctx, c2, d2))
                if after2 > before2:
                    continue
                score = (after2 - before2, abs((d2 - d).days))
                if best is None or score < best[0]:
                    best = (score, d2, c2, lbl)
            if best:
                _, d2, c2, lbl = best
                option = ("SWAP_OFF", [(e.id, d, cur, WORK), (e.id, d2, WORK, lbl)], c2)
        if option is None:
            rejected.append({"employee_id": e.id, "name": e.name,
                             "reason": "would exceed weekly-off / consecutive-day limits and has no other day this "
                                       "week that can be given off without creating another gap"})
            continue

        kind, changes, newcells = option
        after = validate(work_ctx, newcells, include_config=False)
        after_keys = {i.key for i in after["issues"]}
        new_err = [i for i in after["issues"] if i.key not in base_keys and i.severity == "error"]
        new_warn = [i for i in after["issues"] if i.key not in base_keys and i.severity == "warning"]
        resolved = [i for i in base["issues"] if i.key not in after_keys]
        pdp = allocate_day(work_ctx, d, _working(work_ctx, newcells, d)).get(pid)
        resolves = pdp is not None and pdp.shortfall == 0
        wl, wn = _week_load(work_ctx, newcells, e.id, d)
        text = (f"Ask {e.name} to work on {fmt(d)}" if kind == "ADD_WORK" else
                f"Assign {e.name} (already working on {fmt(d)} but not covering any process) as BACKUP" if kind == "ASSIGN_ONLY" else
                f"Ask {e.name} to work on {fmt(d)} and move their off to {fmt(changes[1][1])}")
        item = {
            "employee_id": e.id, "name": e.name, "kind": kind + ("+ASSIGN" if add_assignment else ""),
            "role": role or "CROSS_COVER", "resolves": resolves, "text": text,
            "changes": [{"employee_id": a, "date": b.isoformat(), "from": c, "to": t} for a, b, c, t in changes],
            "add_assignment": add_assignment,
            "candidate": {
                "currently": cur, "works_that_week_after": f"{wl}/{wn} days",
                "assigned_to": sorted({ctx.proc_label(x) for x, _ in ctx.emp_procs[e.id]}) or ["no process (pod lead / unassigned)"],
                "pod": ctx.pods.get(e.pod_id, {}).get("name"),
            },
            "impact": {
                "errors_before": base["summary"]["errors"], "errors_after": after["summary"]["errors"],
                "coverage_before": base["summary"]["coverage_pct"], "coverage_after": after["summary"]["coverage_pct"],
                "new_errors": [i.title for i in new_err], "new_warnings": [i.title for i in new_warn],
                "resolved": [i.title for i in resolved],
            },
            "side_effects": ([f"requires adding {e.name} as BACKUP on {ctx.proc_label(pid)}"] if add_assignment else [])
                            + [f"new warning: {t}" for t in [i.title for i in new_warn][:3]],
            "safe": not new_err,
            "_rank": (not resolves, len(new_warn), kind_rank, len(changes)),
        }
        (safe if item["safe"] else unsafe).append(item)

    # nothing simple works → ask the repair solver for a validated multi-person re-plan of the affected weeks
    if not any(x["resolves"] for x in safe):
        from .repair import repair, describe_changes
        gap_emps = {e for e, _ in ctx.proc_emps[pid]}
        rep = repair(ctx, cells, {k: cells[k] for k in locked if k in cells}, gap_emps, {d},
                     target_errors=base["summary"]["errors"] - 1, time_limit=4.0)
        val = rep["validation"]
        new_keys = {i.key for i in val["issues"]} - base_keys
        new_err = [i for i in val["issues"] if i.key in new_keys and i.severity == "error"]
        pdp = val["coverage"].get(pid, {}).get(d.isoformat())
        if rep["diffs"] and pdp and pdp["covered"] >= pdp["required"]:
            ch = describe_changes(ctx, rep["diffs"])
            item = {"employee_id": None, "name": f"{len({c['employee_id'] for c in ch})} people", "kind": "REPLAN",
                    "role": "RE-PLAN", "resolves": True,
                    "text": f"Re-plan {len(ch)} day(s) for {len({c['employee_id'] for c in ch})} people ({rep['scope']})",
                    "changes": [{"employee_id": c["employee_id"], "date": c["date"], "from": c["from"], "to": c["to"],
                                 "employee": c["employee"]} for c in ch],
                    "add_assignment": None,
                    "candidate": {"scope": rep["scope"]},
                    "impact": {"errors_before": base["summary"]["errors"], "errors_after": val["summary"]["errors"],
                               "coverage_before": base["summary"]["coverage_pct"], "coverage_after": val["summary"]["coverage_pct"],
                               "new_errors": [i.title for i in new_err], "new_warnings": [],
                               "resolved": [i.title for i in base["issues"] if i.key not in {x.key for x in val["issues"]}]},
                    "side_effects": [f"{c['employee']}: {c['date'][8:]} {c['from']}→{c['to']}" for c in ch[:6]],
                    "safe": not new_err, "_rank": (False, 9, 9, len(ch))}
            (safe if item["safe"] else unsafe).append(item)

    for lst in (safe, unsafe):
        lst.sort(key=lambda s: s["_rank"])
        for s in lst:
            s.pop("_rank")
    for u in unsafe:
        u["unsafe_reason"] = "would create: " + "; ".join(u["impact"]["new_errors"][:3])
    return {"gap": gap, "suggestions": safe[:limit], "unsafe": unsafe[:4], "rejected": rejected[:8]}