"""Localized roster repair: re-solve only the affected people and weeks, widening the scope only if needed.

Everything outside the scope is frozen at its current value, and every manager-locked cell is frozen too.
Scope ladder: people sharing the affected processes (affected week) -> + adjacent weeks (rest rules cross week
borders) -> whole pod -> all employees -> whole month.
"""
from __future__ import annotations

from . import solver
from .context import Ctx, OFF
from .validator import validate


def diff_cells(old: dict, new: dict, skip=lambda k: False) -> list:
    return [(k, old.get(k), v) for k, v in new.items() if old.get(k) != v and not skip(k)]


def describe_changes(ctx: Ctx, diffs: list) -> list:
    return [{"employee_id": k[0], "employee": ctx.emps[k[0]].name, "date": k[1].isoformat(),
             "from": f, "to": t}
            for k, f, t in sorted(diffs, key=lambda x: (x[0][1], ctx.emps[x[0][0]].name))]


def repair(ctx: Ctx, cells: dict, locked: dict, seed_emps: set, seed_dates: set,
           target_errors: int = 0, time_limit: float = 6.0, workers: int = 4) -> dict:
    related = set(seed_emps)
    for e in list(seed_emps):
        for pid, _ in ctx.emp_procs.get(e, []):
            related |= {x for x, _ in ctx.proc_emps[pid]}
    pods = {ctx.emps[e].pod_id for e in related} - {None}
    pod_emps = {e for e, x in ctx.emps.items() if x.pod_id in pods} | related
    weeks = {ctx.week_of[d] for d in seed_dates if d in ctx.week_of} or set(range(len(ctx.weeks)))
    every = set(range(len(ctx.weeks)))
    wide = {w + k for w in weeks for k in (-1, 0, 1) if 0 <= w + k < len(ctx.weeks)}
    stages, seen = [], set()
    for label, emps, wk in [("people sharing the affected processes · affected week", related, weeks),
                            ("people sharing the affected processes · affected + adjacent weeks", related, wide),
                            ("whole pod · affected + adjacent weeks", pod_emps, wide),
                            ("all employees · affected + adjacent weeks", set(ctx.emps), wide),
                            ("all employees · whole month", set(ctx.emps), every)]:
        sig = (frozenset(emps), frozenset(wk))
        if sig not in seen:
            seen.add(sig)
            stages.append((label, emps, wk))

    best = None
    for idx, (label, emps, wk) in enumerate(stages):
        freeze = {(e, d): cells.get((e, d), OFF) for e in ctx.emps for d in ctx.days
                  if not (e in emps and ctx.week_of[d] in wk)}
        freeze.update(locked)                                   # manager locks are never touched
        res = solver.generate(ctx, locked=freeze, previous=cells, profile="minimal_change",
                              time_limit=time_limit, workers=workers)
        val = validate(ctx, res.cells, include_config=False)
        diffs = diff_cells(cells, res.cells)
        cand = (val["summary"]["errors"], len(diffs), idx)
        if best is None or cand < best[0]:
            best = (cand, res, val, diffs, label, len(emps), len(wk))
        if val["summary"]["errors"] <= target_errors:
            break
    _, res, val, diffs, label, n_emps, n_weeks = best
    return {"cells": res.cells, "validation": val, "diffs": diffs, "scope": label,
            "scope_employees": n_emps, "scope_weeks": n_weeks, "solver_status": res.status}


