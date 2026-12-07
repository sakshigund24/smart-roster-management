"""Day-level coverage allocation.

Given who is WORKING on a day, decide who covers which process so that the clients' minimum
staffing is met as well as possible. An employee who works can serve up to `cap` *brands*
per day (a person handling all processes of one brand serves that brand, not each process
separately), which is what makes multi-brand floaters and shared resources realistic.

This is the single source of truth for "is this process covered today" and is shared by the
validator, the suggestion engine and (in model form) the CP-SAT solver.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ortools.sat.python import cp_model

from .context import Ctx, windows_overlap


@dataclass
class ProcDay:
    required: int
    covered: int
    employees: list = field(default_factory=list)   # employee ids allocated to this process today
    candidates: list = field(default_factory=list)  # working + assigned (may exceed `employees`)

    @property
    def shortfall(self) -> int:
        return max(0, self.required - self.covered)


def allocate_day(ctx: Ctx, d: date, working: frozenset) -> dict:
    key = ("alloc", d, working)
    hit = ctx.cache.get(key)
    if hit is not None:
        return hit

    demand = {pid: ctx.required(pid, d) for pid in ctx.procs}
    demand = {pid: r for pid, r in demand.items() if r > 0}
    cands = {pid: [(e, role) for e, role in ctx.proc_emps[pid] if e in working] for pid in demand}

    # Which brands does each working employee have to choose between today?
    emp_brands: dict[int, set] = {}
    for pid, lst in cands.items():
        b = ctx.brand_of(pid)
        for e, _ in lst:
            emp_brands.setdefault(e, set()).add(b)

    # shift window an employee needs for each brand today (union of the processes they would cover)
    win: dict[tuple, tuple] = {}
    for pid, lst in cands.items():
        b = ctx.brand_of(pid)
        w = ctx.window(pid)
        for e, _ in lst:
            cur = win.get((e, b))
            win[(e, b)] = w if cur is None else (min(cur[0], w[0]), max(cur[1], w[1]))
    clashes = [(e, b1, b2) for e, bs in emp_brands.items() for b1 in bs for b2 in bs
               if b1 < b2 and windows_overlap(win[(e, b1)], win[(e, b2)])]

    contested = bool(clashes) or any(len(bs) > ctx.emps[e].cap for e, bs in emp_brands.items())
    chosen: dict[tuple, bool] = {}
    if not contested:
        for e, bs in emp_brands.items():
            for b in bs:
                chosen[(e, b)] = True
    else:
        m = cp_model.CpModel()
        bv = {(e, b): m.NewBoolVar(f"b{e}_{b}") for e, bs in emp_brands.items() for b in bs}
        for e, bs in emp_brands.items():
            m.Add(sum(bv[(e, b)] for b in bs) <= ctx.emps[e].cap)
        for e, b1, b2 in clashes:          # cannot serve two brands whose working hours overlap
            m.Add(bv[(e, b1)] + bv[(e, b2)] <= 1)
        obj = []
        for pid, r in demand.items():
            b = ctx.brand_of(pid)
            s = m.NewIntVar(0, r, f"s{pid}")
            m.Add(sum(bv[(e, b)] for e, _ in cands[pid]) + s >= r)
            obj.append(1000 * s)
        # prefer PRIMARY resources over BACKUP ones when there is a choice
        backup_only: dict[tuple, bool] = {}
        for pid, lst in cands.items():
            b = ctx.brand_of(pid)
            for e, role in lst:
                backup_only[(e, b)] = backup_only.get((e, b), True) and role == "BACKUP"
        obj += [bv[k] for k, v in backup_only.items() if v]
        m.Minimize(sum(obj))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 2.0
        solver.parameters.num_workers = 1
        solver.parameters.random_seed = 1
        solver.Solve(m)
        for k, v in bv.items():
            chosen[k] = bool(solver.Value(v))

    out = {}
    for pid, r in demand.items():
        b = ctx.brand_of(pid)
        emps = [e for e, _ in cands[pid] if chosen.get((e, b))]
        out[pid] = ProcDay(required=r, covered=len(emps), employees=emps,
                           candidates=[e for e, _ in cands[pid]])
    ctx.cache[key] = out
    return out


def day_shortfall(ctx: Ctx, d: date, working: frozenset) -> int:
    return sum(pd.shortfall for pd in allocate_day(ctx, d, working).values())
