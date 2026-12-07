"""Roster generation with Google OR-Tools CP-SAT.

Decision variable  w[e,d] ∈ {0,1}   employee e works on day d
Helper variable    b[e,d,B] ∈ {0,1} employee e (who works) serves brand B on day d
                   Σ_B b[e,d,B] ≤ cap_e                       (a person can serve only so many brands per day)
                   coverage(p,d) = Σ_{e assigned to p} b[e,d,brand(p)]

MANDATORY (hard) constraints
  * approved leave / comp-off  → not working
  * manager-locked cells       → keep exactly as locked
  * no assigned process operates that day (Sunday-off, public holiday...) → not working
  * employee's fixed weekly-off weekday → not working
  * weekly rest: in each Mon–Sun block, working days ≤ (7 − weekly_offs)  (prorated at month edges)
  * max consecutive working days

COVERAGE is modelled with shortfall variables and a very large penalty rather than as a hard
constraint. That way, when the client requirements genuinely cannot be met (e.g. the only
person on a 365-day process is on leave) we still get the best possible roster *and* an exact
list of the uncovered slots, instead of the solver just answering "infeasible".

PREFERENCES (soft, small penalties): preferred off weekdays, pending leave requests,
fairness of Sunday/holiday work, stability versus a previous roster (minimal-change regeneration).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date

from ortools.sat.python import cp_model

from .context import Ctx, WORK, windows_overlap

PROFILES = {
    # name: weights
    "balanced":         dict(gap=10000, pref=5,  pending=15, stability=20, fairness=3,  offspread=3),
    "preference_first": dict(gap=10000, pref=25, pending=60, stability=20, fairness=1,  offspread=1),
    "fairness_first":   dict(gap=10000, pref=2,  pending=10, stability=20, fairness=20, offspread=10),
    "minimal_change":   dict(gap=10000, pref=1,  pending=10, stability=80, fairness=1,  offspread=0),
}
PROFILE_LABELS = {
    "balanced": "Balanced (default)",
    "preference_first": "Employee preferences first",
    "fairness_first": "Fair Sunday/holiday sharing first",
    "minimal_change": "Minimal change vs. current roster",
}


@dataclass
class SolveResult:
    cells: dict
    status: str
    objective: float | None
    wall_time: float
    soft_rest: bool = False
    notes: list = field(default_factory=list)


def generate(ctx: Ctx, locked: dict | None = None, previous: dict | None = None,
             profile: str = "balanced", time_limit: float = 15.0, workers: int = 4,
             soft_rest: bool = False, seed: int = 7) -> SolveResult:
    """locked: {(emp_id, date): status}   previous: {(emp_id, date): status} (for stability)."""
    locked = locked or {}
    wts = PROFILES.get(profile, PROFILES["balanced"])
    t0 = time.time()
    res = _solve(ctx, locked, previous, wts, time_limit, workers, soft_rest, seed)
    if res is None:
        # Hard rest rules can only be infeasible when manual locks/fixed rules force overwork.
        res = _solve(ctx, locked, previous, wts, time_limit, workers, True, seed)
        res.notes.append("Weekly-off / consecutive-day rules could not all be honoured because of locked "
                         "cells or fixed rules; they are reported as violations.")
    res.wall_time = time.time() - t0
    return res


def _solve(ctx, locked, previous, wts, time_limit, workers, soft_rest, seed=7) -> SolveResult | None:
    m = cp_model.CpModel()
    days = ctx.days
    w: dict = {}
    obj: list = []

    # ---------------------------------------------------------------- work variables + fixed rules
    for e in ctx.emps.values():
        for d in days:
            v = m.NewBoolVar(f"w{e.id}_{d.day}")
            w[e.id, d] = v
            lock = locked.get((e.id, d))
            if ctx.approved_leave(e.id, d):
                m.Add(v == 0)
            elif lock is not None:
                m.Add(v == (1 if lock == WORK else 0))
            elif not ctx.workable(e.id, d):
                m.Add(v == 0)
            elif e.fixed_off is not None and d.weekday() == e.fixed_off:
                m.Add(v == 0)

    def is_free(e, d):  # variable is not pinned by a rule/lock
        return not (ctx.approved_leave(e.id, d) or locked.get((e.id, d)) is not None
                    or not ctx.workable(e.id, d)
                    or (e.fixed_off is not None and d.weekday() == e.fixed_off))

    # ---------------------------------------------------------------- weekly rest + consecutive days
    for e in ctx.emps.values():
        for block in ctx.weeks:
            limit = ctx.max_work_in_block(e, len(block))
            expr = sum(w[e.id, d] for d in block)
            if soft_rest:
                over = m.NewIntVar(0, len(block), f"ow{e.id}_{block[0].day}")
                m.Add(expr - limit <= over)
                obj.append(5000 * over)
            else:
                m.Add(expr <= limit)
        k = e.max_consecutive
        if k < len(days):
            for i in range(len(days) - k):
                expr = sum(w[e.id, days[j]] for j in range(i, i + k + 1))
                if soft_rest:
                    over = m.NewIntVar(0, 1, f"oc{e.id}_{i}")
                    m.Add(expr - k <= over)
                    obj.append(5000 * over)
                else:
                    m.Add(expr <= k)

    # ---------------------------------------------------------------- coverage
    b: dict = {}
    for d in days:
        emp_brand_used: dict[int, set] = {}
        for pid in ctx.procs:
            req = ctx.required(pid, d)
            if req <= 0:
                continue
            br = ctx.brand_of(pid)
            terms = []
            for eid, role in ctx.proc_emps[pid]:
                key = (eid, d, br)
                if key not in b:
                    b[key] = m.NewBoolVar(f"b{eid}_{d.day}_{br}")
                    m.Add(b[key] <= w[eid, d])
                    emp_brand_used.setdefault(eid, set()).add(br)
                terms.append(b[key])
            s = m.NewIntVar(0, req, f"gap{pid}_{d.day}")
            m.Add(sum(terms) + s >= req) if terms else m.Add(s >= req)
            obj.append(wts["gap"] * s)
        for eid, brs in emp_brand_used.items():
            m.Add(sum(b[eid, d, br] for br in brs) <= ctx.emps[eid].cap)
            # no overlapping responsibilities: two brands with overlapping working hours are exclusive
            win: dict = {}
            for pid, _role in ctx.emp_procs[eid]:
                if ctx.required(pid, d) > 0:
                    br, w_ = ctx.brand_of(pid), ctx.window(pid)
                    cur = win.get(br)
                    win[br] = w_ if cur is None else (min(cur[0], w_[0]), max(cur[1], w_[1]))
            bl = sorted(brs)
            for i in range(len(bl)):
                for j in range(i + 1, len(bl)):
                    if windows_overlap(win[bl[i]], win[bl[j]]):
                        m.Add(b[eid, d, bl[i]] + b[eid, d, bl[j]] <= 1)
        # tiny preference for using PRIMARY resources before BACKUP ones
        for eid, brs in emp_brand_used.items():
            for br in brs:
                roles = [r for pid, r in ctx.emp_procs[eid]
                         if ctx.brand_of(pid) == br and ctx.required(pid, d) > 0]
                if roles and all(r == "BACKUP" for r in roles):
                    obj.append(b[eid, d, br])

    # ---------------------------------------------------------------- preferences
    for e in ctx.emps.values():
        for d in days:
            if not is_free(e, d):
                continue
            if d.weekday() in (e.pref_off or []):
                obj.append(wts["pref"] * w[e.id, d])
            if ctx.pending_leave(e.id, d):
                obj.append(wts["pending"] * w[e.id, d])
            if previous is not None and (e.id, d) in previous:
                if previous[e.id, d] == WORK:
                    obj.append(-wts["stability"] * w[e.id, d])   # constant offset ignored
                else:
                    obj.append(wts["stability"] * w[e.id, d])

    # fairness: spread Sunday / public-holiday work
    special = [d for d in days if d.weekday() == 6 or ctx.is_holiday(d)]
    if special and wts["fairness"]:
        peak = m.NewIntVar(0, len(special), "peak_special")
        for e in ctx.emps.values():
            free = [d for d in special if is_free(e, d)]
            if free:
                m.Add(sum(w[e.id, d] for d in free) <= peak)
        obj.append(wts["fairness"] * peak)

    # fairness of weekly offs: avoid piling everybody's off onto the same weekday
    if wts.get("offspread"):
        free_emps = list(ctx.emps.values())
        offpeak = m.NewIntVar(0, len(free_emps), "offpeak")
        for d in days:
            if d in special:
                continue
            terms = [1 - w[e.id, d] for e in free_emps if is_free(e, d)]
            if terms:
                m.Add(sum(terms) <= offpeak)
        obj.append(wts["offspread"] * offpeak)

    m.Minimize(sum(obj))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = workers
    solver.parameters.random_seed = seed
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None

    cells = {}
    for (eid, d), v in w.items():
        if solver.Value(v):
            cells[eid, d] = WORK
        else:
            lk = locked.get((eid, d))
            cells[eid, d] = lk if (lk is not None and lk != WORK and not ctx.approved_leave(eid, d)) \
                else ctx.non_work_label(eid, d)
    return SolveResult(cells=cells, status=solver.StatusName(status),
                       objective=solver.ObjectiveValue(), wall_time=0.0, soft_rest=soft_rest)