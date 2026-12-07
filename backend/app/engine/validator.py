"""Independent roster validator.

It looks only at the roster cells + configuration (never at how the roster was produced), so it
works equally for solver output and for manual edits. Issues are split into

  error    – a mandatory constraint is broken (client coverage, leave, weekly rest ...)  → blocks publishing
  warning  – a preference / soft rule is broken or there is a structural risk              → review
  info     – FYI
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import date

from .allocation import allocate_day
from .context import Ctx, WORK, WEEKDAYS, OFF, HOL, LEAVE, COMP, windows_overlap

ERROR, WARNING, INFO = "error", "warning", "info"

CATEGORY = {
    "NO_COVERAGE": "coverage", "UNDERSTAFFED": "coverage", "MULTI_BRAND_IMPACT": "coverage",
    "NO_ASSIGNED_RESOURCE": "staffing", "INSUFFICIENT_HEADCOUNT": "staffing", "NO_BACKUP": "staffing",
    "WORK_ON_LEAVE": "leave", "PENDING_LEAVE_WORKED": "leave",
    "WEEKLY_OFF_VIOLATION": "weekly_off", "MAX_CONSECUTIVE_DAYS": "weekly_off", "FIXED_OFF_VIOLATION": "weekly_off",
    "OVERLAPPING_ASSIGNMENT": "overlap", "OVER_ALLOCATED": "overlap", "SHIFT_MISMATCH": "overlap",
    "AVAILABILITY_CONFLICT": "availability",
    "PREFERENCE_PREFERRED_OFF": "preference",
}
CATEGORY_LABELS = {"coverage": "Coverage gaps", "staffing": "Insufficient staffing", "leave": "Leave conflicts",
                   "weekly_off": "Weekly-off / rest rules", "overlap": "Overlapping assignments",
                   "availability": "Availability conflicts", "preference": "Unfulfilled preferences"}


def roster_status(summary: dict) -> str:
    """OPTIMAL = every mandatory constraint met and nothing to flag; FEASIBLE = mandatory constraints met but
    preferences/risks remain; INFEASIBLE = at least one mandatory constraint (coverage, leave, rest rules) is broken."""
    if summary["errors"] > 0:
        return "INFEASIBLE"
    return "FEASIBLE" if summary["warnings"] > 0 else "OPTIMAL"


@dataclass
class Issue:
    severity: str
    code: str
    title: str
    message: str
    date: str | None = None
    employee_id: int | None = None
    process_id: int | None = None
    brand_id: int | None = None
    pod_id: int | None = None
    details: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.code}|{self.employee_id}|{self.process_id}|{self.date}"

    def to_dict(self):
        d = asdict(self)
        d["key"] = self.key
        d["category"] = CATEGORY.get(self.code, "other")
        return d


def fmt(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]} {d.day} {d.strftime('%b')}"


def minutes(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


# ---------------------------------------------------------------------- employee-level rules
def employee_rule_issues(ctx: Ctx, eid: int, cells: dict) -> list:
    """Weekly rest, consecutive days, leave and fixed-off rules for one employee."""
    e = ctx.emps[eid]
    out: list[Issue] = []
    for block in ctx.weeks:
        worked = [d for d in block if cells.get((eid, d)) == WORK]
        limit = ctx.max_work_in_block(e, len(block))
        if len(worked) > limit:
            out.append(Issue(ERROR, "WEEKLY_OFF_VIOLATION",
                             f"{e.name}: weekly off entitlement not met",
                             f"{e.name} works {len(worked)} days in the week of {fmt(block[0])}–{fmt(block[-1])} "
                             f"but may work at most {limit} (needs {e.weekly_offs} weekly off).",
                             date=block[0].isoformat(), employee_id=eid, pod_id=e.pod_id,
                             details={"worked": [x.isoformat() for x in worked], "limit": limit}))
    run, start = 0, None
    reported = False
    for d in ctx.days:
        if cells.get((eid, d)) == WORK:
            run += 1
            start = start or d
            if run > e.max_consecutive and not reported:
                out.append(Issue(ERROR, "MAX_CONSECUTIVE_DAYS",
                                 f"{e.name}: too many consecutive working days",
                                 f"{e.name} works more than {e.max_consecutive} days in a row starting {fmt(start)}.",
                                 date=start.isoformat(), employee_id=eid, pod_id=e.pod_id))
                reported = True
        else:
            run, start, reported = 0, None, False
    for d in ctx.days:
        if cells.get((eid, d)) != WORK:
            continue
        lv = ctx.approved_leave(eid, d)
        if lv:
            out.append(Issue(ERROR, "WORK_ON_LEAVE", f"{e.name} is rostered on approved leave",
                             f"{e.name} has approved {lv.type.replace('_', ' ').lower()} on {fmt(d)} but is rostered to work.",
                             date=d.isoformat(), employee_id=eid, pod_id=e.pod_id))
        if e.fixed_off is not None and d.weekday() == e.fixed_off:
            out.append(Issue(ERROR, "FIXED_OFF_VIOLATION", f"{e.name} works on their fixed weekly off",
                             f"{e.name}'s configured weekly off is {WEEKDAYS[e.fixed_off]}; rostered on {fmt(d)}.",
                             date=d.isoformat(), employee_id=eid, pod_id=e.pod_id))
    return out


def preference_issues(ctx: Ctx, eid: int, cells: dict) -> list:
    e = ctx.emps[eid]
    out = []
    pref = [d for d in ctx.days if cells.get((eid, d)) == WORK and d.weekday() in (e.pref_off or [])]
    if pref:
        names = "/".join(WEEKDAYS[x] for x in e.pref_off)
        out.append(Issue(WARNING, "PREFERENCE_PREFERRED_OFF", f"{e.name}: preferred off day(s) not honoured",
                         f"{e.name} prefers {names} off but works on {len(pref)} such day(s): "
                         + ", ".join(fmt(d) for d in pref[:6]) + ("…" if len(pref) > 6 else "")
                         + ". Client coverage takes priority over preferences.",
                         employee_id=eid, pod_id=e.pod_id, details={"dates": [d.isoformat() for d in pref]}))
    unavail = [d for d in ctx.days if cells.get((eid, d)) == WORK and not ctx.workable(eid, d)
               and not ctx.approved_leave(eid, d)]
    if unavail:
        out.append(Issue(WARNING, "AVAILABILITY_CONFLICT", f"{e.name}: rostered when none of their processes operate",
                         f"{e.name} is rostered on " + ", ".join(fmt(d) for d in unavail[:6])
                         + (" …" if len(unavail) > 6 else "")
                         + " but every process they are assigned to is closed that day (Sunday-off / public holiday).",
                         employee_id=eid, pod_id=e.pod_id, details={"dates": [d.isoformat() for d in unavail]}))
    pend = [d for d in ctx.days if cells.get((eid, d)) == WORK and ctx.pending_leave(eid, d)]
    if pend:
        out.append(Issue(WARNING, "PENDING_LEAVE_WORKED", f"{e.name}: pending leave request overlaps work",
                         f"{e.name} has a PENDING leave request for " + ", ".join(fmt(d) for d in pend)
                         + " but is rostered to work. Approve or reject the request.",
                         employee_id=eid, pod_id=e.pod_id, details={"dates": [d.isoformat() for d in pend]}))
    return out


# ---------------------------------------------------------------------- configuration checks
def config_issues(ctx: Ctx) -> list:
    out: list[Issue] = []
    for pid, p in ctx.procs.items():
        label = ctx.proc_label(pid)
        brand = ctx.brands[p.brand_id]
        team = ctx.proc_emps[pid]
        any_req = any(ctx.required(pid, d) > 0 for d in ctx.days)
        if any_req and not team:
            out.append(Issue(ERROR, "NO_ASSIGNED_RESOURCE", f"{label}: nobody is assigned",
                             f"{label} needs coverage but no employee is assigned to it. Add an assignment in Setup → Assignments.",
                             process_id=pid, brand_id=p.brand_id, pod_id=brand["pod_id"]))
            continue
        peak = max([ctx.required(pid, d) for d in ctx.days] or [0])
        if team and peak > len(team):
            out.append(Issue(ERROR, "INSUFFICIENT_HEADCOUNT", f"{label}: not enough people assigned",
                             f"{label} needs up to {peak} people on some days but only {len(team)} are assigned.",
                             process_id=pid, brand_id=p.brand_id, pod_id=brand["pod_id"]))
        # single point of failure: sole resource but the process runs more days than that person can work
        if team and len(team) == 1:
            eid = team[0][0]
            e = ctx.emps[eid]
            if ctx.op_days_per_week(pid) > 7 - e.weekly_offs:
                out.append(Issue(WARNING, "NO_BACKUP", f"{label}: single resource, no backup",
                                 f"{e.name} is the only person on {label}, which runs {ctx.op_days_per_week(pid)} days a week "
                                 f"while {e.name} must have {e.weekly_offs} weekly off. Every weekly off will leave a gap "
                                 f"unless a BACKUP resource is assigned.",
                                 employee_id=eid, process_id=pid, brand_id=p.brand_id, pod_id=e.pod_id))
        for eid, role in team:
            e = ctx.emps[eid]
            if minutes(p.shift_start) < minutes(e.shift_start) or minutes(p.shift_end) > minutes(e.shift_end):
                out.append(Issue(WARNING, "SHIFT_MISMATCH", f"{e.name}: shift incompatible with {label}",
                                 f"{label} runs {p.shift_start}–{p.shift_end} but {e.name} is available "
                                 f"{e.shift_start}–{e.shift_end}.",
                                 employee_id=eid, process_id=pid, brand_id=p.brand_id, pod_id=e.pod_id))
    for eid, e in ctx.emps.items():
        prim = {}
        for pid, role in ctx.emp_procs[eid]:
            if role == "PRIMARY":
                br, w_ = ctx.brand_of(pid), ctx.window(pid)
                cur = prim.get(br)
                prim[br] = w_ if cur is None else (min(cur[0], w_[0]), max(cur[1], w_[1]))
        bl = sorted(prim)
        clash = [(a, b_) for i, a in enumerate(bl) for b_ in bl[i + 1:] if windows_overlap(prim[a], prim[b_])]
        if clash:
            names = ", ".join(f"{ctx.brands[a]['name']} + {ctx.brands[b_]['name']}" for a, b_ in clash)
            out.append(Issue(WARNING, "OVERLAPPING_ASSIGNMENT", f"{e.name}: overlapping brand responsibilities",
                             f"{e.name} is PRIMARY on brands with overlapping working hours ({names}). "
                             f"They can serve only one of them at a time, so the other will show gaps on days both are required.",
                             employee_id=eid, pod_id=e.pod_id))
        per_brand: dict = {}
        for a in ctx.assigns:
            if a.employee_id == eid and a.process_id in ctx.procs:
                b = ctx.brand_of(a.process_id)
                per_brand[b] = max(per_brand.get(b, 0), a.allocation)
        tot = sum(per_brand.values())
        if tot > 100 * e.cap:
            out.append(Issue(WARNING, "OVER_ALLOCATED", f"{e.name}: over-allocated",
                             f"{e.name}'s brand allocations add up to {tot}% (capacity {100 * e.cap}%).",
                             employee_id=eid, pod_id=e.pod_id))
    return out


# ---------------------------------------------------------------------- the main entry point
def validate(ctx: Ctx, cells: dict, include_config: bool = True) -> dict:
    issues: list[Issue] = list(config_issues(ctx)) if include_config else []
    for eid in ctx.emps:
        issues += employee_rule_issues(ctx, eid, cells)
        issues += preference_issues(ctx, eid, cells)

    coverage: dict = {}      # process_id -> iso date -> {required, covered, employees}
    gap_by_emp_day: dict = {}
    req_total = cov_total = 0
    for d in ctx.days:
        working = frozenset(e for e in ctx.emps if cells.get((e, d)) == WORK)
        alloc = allocate_day(ctx, d, working)
        for pid, pd in alloc.items():
            coverage.setdefault(pid, {})[d.isoformat()] = {
                "required": pd.required, "covered": pd.covered, "employees": pd.employees}
            req_total += pd.required
            cov_total += min(pd.required, pd.covered)
            if pd.shortfall:
                issues.append(_gap_issue(ctx, cells, d, pid, pd))
                for eid, _ in ctx.proc_emps[pid]:
                    if cells.get((eid, d)) != WORK:
                        gap_by_emp_day.setdefault((eid, d), set()).add(pid)
    # double-booking: someone is working but needed by several brands at overlapping hours
    seen_over = set()
    for i in list(issues):
        if i.code in ("NO_COVERAGE", "UNDERSTAFFED"):
            for c in i.details.get("causes", []):
                if c["status"] == "COMMITTED" and (c["employee_id"], i.date) not in seen_over:
                    seen_over.add((c["employee_id"], i.date))
                    e = ctx.emps[c["employee_id"]]
                    d_ = date.fromisoformat(i.date)
                    brands_ = sorted({ctx.brands[ctx.brand_of(p)]["name"] for p, _ in ctx.emp_procs[e.id]
                                      if ctx.required(p, d_) > 0})
                    issues.append(Issue(ERROR, "OVERLAPPING_ASSIGNMENT", f"{e.name} is double-booked on {fmt(d_)}",
                                        f"{e.name} is needed by {', '.join(brands_)} on {fmt(d_)} at overlapping hours "
                                        f"(or beyond their {e.cap}-brand daily capacity) and cannot cover all of them.",
                                        date=i.date, employee_id=e.id, pod_id=e.pod_id,
                                        details={"brands": brands_}))
    # one person's absence causing gaps in several brands
    for (eid, d), pids in gap_by_emp_day.items():
        brands = {ctx.brand_of(p) for p in pids}
        if len(brands) >= 2:
            e = ctx.emps[eid]
            issues.append(Issue(WARNING, "MULTI_BRAND_IMPACT", f"{e.name}'s absence on {fmt(d)} affects {len(brands)} brands",
                                f"{e.name} is {_status_text(ctx, cells, eid, d)} on {fmt(d)}, leaving gaps in: "
                                + ", ".join(sorted(ctx.proc_label(p) for p in pids)) + ".",
                                date=d.isoformat(), employee_id=eid, pod_id=e.pod_id,
                                details={"processes": sorted(pids)}))

    sev_rank = {ERROR: 0, WARNING: 1, INFO: 2}
    issues.sort(key=lambda i: (sev_rank[i.severity], i.date or "", i.code))
    summary = {
        "errors": sum(i.severity == ERROR for i in issues),
        "warnings": sum(i.severity == WARNING for i in issues),
        "coverage_gaps": sum(i.code in ("NO_COVERAGE", "UNDERSTAFFED") for i in issues),
        "uncovered_slots": req_total - cov_total,
        "required_slots": req_total,
        "covered_slots": cov_total,
        "coverage_pct": round(100 * cov_total / req_total, 2) if req_total else 100.0,
    }
    summary["status"] = roster_status(summary)
    summary["preference_violations"] = sum(len(i.details.get("dates", [])) for i in issues
                                           if i.code in ("PREFERENCE_PREFERRED_OFF", "PENDING_LEAVE_WORKED"))
    return {"issues": issues, "coverage": coverage, "stats": employee_stats(ctx, cells), "summary": summary}


def _status_text(ctx, cells, eid, d) -> str:
    s = cells.get((eid, d))
    e = ctx.emps[eid]
    if s == LEAVE:
        return "on approved leave"
    if s == COMP:
        return "on comp-off"
    if s == HOL:
        return "off for the public holiday"
    if s == OFF:
        if e.fixed_off is not None and d.weekday() == e.fixed_off:
            return f"on their fixed weekly off ({WEEKDAYS[e.fixed_off]})"
        if not ctx.workable(eid, d):
            return "off (their process does not operate today)"
        return "on weekly off"
    return "not rostered"


def _gap_issue(ctx: Ctx, cells: dict, d: date, pid: int, pd) -> Issue:
    p = ctx.procs[pid]
    brand = ctx.brands[p.brand_id]
    label = ctx.proc_label(pid)
    team = ctx.proc_emps[pid]
    causes = []
    for eid, role in team:
        e = ctx.emps[eid]
        tag = " (backup)" if role == "BACKUP" else ""
        if cells.get((eid, d)) == WORK:
            if eid in pd.employees:
                causes.append({"employee_id": eid, "status": "COVERING", "text": f"{e.name}{tag} is covering"})
            else:
                other = sorted({ctx.brands[ctx.brand_of(p2)]["name"] for p2, pd2 in
                                [(p2, a2) for p2, a2 in allocate_day(ctx, d, frozenset(
                                    x for x in ctx.emps if cells.get((x, d)) == WORK)).items()]
                                if eid in pd2.employees and p2 != pid and ctx.brand_of(p2) != p.brand_id})
                causes.append({"employee_id": eid, "status": "COMMITTED",
                               "text": f"{e.name}{tag} is working but already committed to "
                                       f"{', '.join(other) if other else 'other brand(s)'} at overlapping hours / full capacity"})
        else:
            causes.append({"employee_id": eid, "status": cells.get((eid, d), OFF),
                           "text": f"{e.name}{tag} is {_status_text(ctx, cells, eid, d)}"})
    code = "NO_COVERAGE" if pd.covered == 0 else "UNDERSTAFFED"
    if not team:
        why = "Nobody is assigned to this process."
    else:
        why = "; ".join(c["text"] for c in causes if c["status"] != "COVERING") + "."
    hint = ("No assigned resource is available — add a backup / cross-cover or move the weekly off or leave."
            if pd.covered == 0 else "Bring in another assigned resource or swap a weekly off.")
    title = (f"No coverage: {label} on {fmt(d)}" if pd.covered == 0
             else f"Understaffed: {label} on {fmt(d)} ({pd.covered}/{pd.required})")
    msg = f"{label} needs {pd.required} on {fmt(d)} but has {pd.covered}. {why} {hint}"
    return Issue(ERROR, code, title, msg, date=d.isoformat(), process_id=pid, brand_id=p.brand_id,
                 pod_id=brand["pod_id"] or next((ctx.emps[e].pod_id for e, _ in team), None),
                 details={"required": pd.required, "covered": pd.covered, "causes": causes,
                          "employees": pd.employees})


def employee_stats(ctx: Ctx, cells: dict) -> dict:
    out = {}
    for eid in ctx.emps:
        c = {"WORK": 0, "OFF": 0, "HOL": 0, "LEAVE": 0, "COMP": 0, "special_worked": 0}
        for d in ctx.days:
            s = cells.get((eid, d), OFF)
            c[s] = c.get(s, 0) + 1
            if s == WORK and (d.weekday() == 6 or ctx.is_holiday(d)):
                c["special_worked"] += 1
        out[eid] = c
    return out