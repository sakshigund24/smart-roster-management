from datetime import date

from app.engine import solver
from app.engine.context import WORK, LEAVE
from app.engine.loader import build_context
from app.engine.suggest import suggest_for_gap
from app.engine.validator import validate

Y, M = 2027, 1


def solve(db, **kw):
    ctx = build_context(db, Y, M)
    return ctx, solver.generate(ctx, time_limit=15, **kw)


def test_sample_data_shape(db):
    ctx = build_context(db, Y, M)
    assert len(ctx.emps) >= 30
    singles = sum(1 for b in ctx.brands if len({e for p in ctx.procs.values() if p.brand_id == b
                                                 for e, r in ctx.proc_emps[p.id] if r == "PRIMARY"}) == 1)
    assert singles / len(ctx.brands) == 0.8


def test_solver_never_breaks_hard_rules(db):
    ctx, res = solve(db)
    assert res.status in ("OPTIMAL", "FEASIBLE")
    v = validate(ctx, res.cells)
    hard = {"WEEKLY_OFF_VIOLATION", "MAX_CONSECUTIVE_DAYS", "WORK_ON_LEAVE", "FIXED_OFF_VIOLATION"}
    assert not [i for i in v["issues"] if i.code in hard]


def test_only_the_unavoidable_gap_is_reported(db):
    """GreenLeaf Tea is a sole resource without backup and its owner is on approved leave."""
    ctx, res = solve(db)
    v = validate(ctx, res.cells)
    gaps = [i for i in v["issues"] if i.code in ("NO_COVERAGE", "UNDERSTAFFED")]
    assert len(gaps) == 2
    assert {ctx.brands[i.brand_id]["name"] for i in gaps} == {"GreenLeaf Tea"}
    assert "approved leave" in gaps[0].message


def test_leave_and_fixed_off_respected(db):
    ctx, res = solve(db)
    for (eid, d), lv in ctx.leaves.items():
        if lv.status == "APPROVED":
            assert res.cells[eid, d] != WORK
    for e in ctx.emps.values():
        if e.fixed_off is not None:
            assert all(res.cells[e.id, d] != WORK for d in ctx.days if d.weekday() == e.fixed_off)


def test_calendars_respected_for_sunday_off_process(db):
    ctx, res = solve(db)
    v = validate(ctx, res.cells)
    for pid, per_day in v["coverage"].items():
        for iso in per_day:
            assert ctx.operates(pid, date.fromisoformat(iso))


def test_365_brand_with_backup_is_fully_covered(db):
    ctx, res = solve(db)
    v = validate(ctx, res.cells)
    pid = next(p.id for p in ctx.procs.values() if ctx.brands[p.brand_id]["name"] == "Glowkart")
    assert all(c["covered"] >= c["required"] for c in v["coverage"][pid].values())
    assert len(v["coverage"][pid]) == 31          # operates every single day incl. Sundays/holidays


def test_peak_day_override_needs_two_people(db):
    ctx, res = solve(db)
    pid = next(p.id for p in ctx.procs.values()
               if ctx.brands[p.brand_id]["name"] == "Lumina Skincare" and p.name == "Customer Support")
    v = validate(ctx, res.cells)
    mondays = [d for d in ctx.days if d.weekday() == 0]
    assert all(v["coverage"][pid][d.isoformat()]["required"] == 2 for d in mondays)


def test_validator_catches_manual_breakage(db):
    ctx, res = solve(db)
    cells = dict(res.cells)
    eid = next(e for e, n in [(e.id, e.name) for e in ctx.emps.values()] if n == "Aarav Mehta")
    first_mon = next(i for i, d in enumerate(ctx.days) if d.weekday() == 0)
    for d in ctx.days[first_mon:first_mon + 8]:
        cells[eid, d] = WORK                                   # a full Mon-Sun week + 1 day, no weekly off
    v = validate(ctx, cells)
    codes = {i.code for i in v["issues"] if i.employee_id == eid}
    assert "WEEKLY_OFF_VIOLATION" in codes and "MAX_CONSECUTIVE_DAYS" in codes


def test_locked_cells_survive_regeneration(db):
    ctx = build_context(db, Y, M)
    eid = next(e.id for e in ctx.emps.values() if e.name == "Kavya Sharma")
    d = date(2027, 1, 11)
    res = solver.generate(ctx, locked={(eid, d): "OFF"}, time_limit=10)
    assert res.cells[eid, d] == "OFF"


def test_change_flags_gap_and_suggests_backup(db):
    ctx, res = solve(db)
    eid = next(e.id for e in ctx.emps.values() if e.name == "Aarav Mehta")
    # find a day where Aarav works and floater is NOT already needed, then remove him
    d = next(d for d in ctx.days if res.cells[eid, d] == WORK and d.weekday() == 2)
    ctx2 = ctx.fork()
    ctx2.add_leave(eid, d)
    cells2 = dict(res.cells)
    cells2[eid, d] = LEAVE
    v = validate(ctx2, cells2)
    gaps = [i for i in v["issues"] if i.code == "NO_COVERAGE" and i.date == d.isoformat()
            and ctx.brands[i.brand_id]["name"] == "Glowkart"]
    if gaps:   # the floater was off that day -> gap must offer a resolution
        s = suggest_for_gap(ctx2, cells2, set(), d, gaps[0].process_id)
        assert s["suggestions"] and s["suggestions"][0]["resolves"]


def test_cross_cover_suggestion_for_unresolvable_gap(db):
    ctx, res = solve(db)
    v = validate(ctx, res.cells)
    gap = next(i for i in v["issues"] if i.code == "NO_COVERAGE")
    s = suggest_for_gap(ctx, res.cells, set(), date.fromisoformat(gap.date), gap.process_id)
    assert s["suggestions"], "same-pod employees should be offered as cross-cover"
    assert s["suggestions"][0]["add_assignment"] is not None
    assert s["suggestions"][0]["resolves"]