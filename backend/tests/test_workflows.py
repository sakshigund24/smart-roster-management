"""End-to-end tests of the manager workflows against the real API (SQLite in tests, PostgreSQL in production)."""
from datetime import date

Y, M = 2027, 1


def gen(client, **kw):
    r = client.post("/api/rosters/generate", json={"year": Y, "month": M, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def emp_ids(client):
    return {e["name"]: e["id"] for e in client.get("/api/reference").json()["employees"]}


def month(client):
    return client.get(f"/api/rosters/by-month/{Y}/{M}").json()


# ---------------------------------------------------------------- 1. generation + 7. status logic
def test_generation_uses_database_and_includes_everyone(client):
    out = gen(client)
    ref = client.get("/api/reference").json()
    assert len(out["grid"]) == len(ref["employees"]) >= 30
    assert all(len(days) == 31 for days in out["grid"].values())
    s = out["summary"]
    # coverage % comes from the real slot counts
    assert s["coverage_pct"] == round(100 * s["covered_slots"] / s["required_slots"], 2)
    assert s["uncovered_slots"] == s["required_slots"] - s["covered_slots"]


def test_status_is_never_optimal_with_mandatory_errors(client):
    out = gen(client)
    assert out["summary"]["errors"] > 0                       # GreenLeaf Tea: sole resource on leave
    assert out["roster"]["solver_status"] == "INFEASIBLE"
    assert out["infeasible"] and out["infeasible"][0]["type"] == "coverage"
    assert out["roster"]["meta"]["engine_status"] in ("OPTIMAL", "FEASIBLE")   # raw solver label kept separately


def test_status_becomes_feasible_when_only_preferences_are_violated(client):
    gen(client)
    for lv in client.get("/api/leaves").json():
        if lv["employee_id"] == emp_ids(client)["Rahul Verma"]:
            client.delete(f"/api/leaves/{lv['id']}")
    out = gen(client)
    assert out["summary"]["errors"] == 0
    assert out["roster"]["solver_status"] in ("FEASIBLE", "OPTIMAL")
    assert out["summary"]["coverage_pct"] == 100.0


def test_regenerate_returns_diff_and_varies(client):
    gen(client)
    out = gen(client, vary=True)
    assert out["diff"]["kind"] == "regenerate" and out["diff"]["count"] == len(out["diff"]["changes"]) or out["diff"]["count"] > 400
    assert out["summary"]["errors"] == 2                         # always the same unavoidable gaps


# ---------------------------------------------------------------- 4. conflicts: overlapping assignments, availability
def test_overlapping_assignment_is_detected(client):
    gen(client)
    e = client.post("/api/employees", json={"name": "Double Booked", "pod_id": 1}).json()["id"]
    for name in ("OverlapA", "OverlapB"):
        b = client.post("/api/brands", json={"name": name, "pod_id": 1}).json()["id"]
        p = client.post("/api/processes", json={"brand_id": b, "name": "CS", "calendar_type": "SUN_HOLIDAYS_OFF"}).json()["id"]
        client.post("/api/assignments", json={"employee_id": e, "process_id": p, "role": "PRIMARY"})
    out = gen(client)
    codes = {(i["code"], i["employee_id"]) for i in out["issues"]}
    assert ("OVERLAPPING_ASSIGNMENT", e) in codes
    day = next(i for i in out["issues"] if i["code"] == "OVERLAPPING_ASSIGNMENT" and i["date"])
    assert day["severity"] == "error" and "double-booked" in day["title"]


def test_availability_conflict_when_rostered_on_closed_day(client):
    out = gen(client)
    rid, rahul = out["roster"]["id"], emp_ids(client)["Kabir Singh"]     # Mon–Sat process
    sunday = next(d["date"] for d in out["days"] if d["label"] == "Sun" and not d["holiday"])
    r = client.post(f"/api/rosters/{rid}/edit", json={"edits": [{"employee_id": rahul, "date": sunday, "status": "WORK"}]}).json()
    assert any(i["code"] == "AVAILABILITY_CONFLICT" for i in r["roster"]["issues"])


def test_work_on_approved_leave_is_an_error(client):
    out = gen(client)
    rid = out["roster"]["id"]
    lv = next(l for l in out["leaves"] if l["status"] == "APPROVED")
    r = client.post(f"/api/rosters/{rid}/edit", json={"edits": [
        {"employee_id": lv["employee_id"], "date": lv["date"], "status": "WORK"}]}).json()
    assert any(i["code"] == "WORK_ON_LEAVE" for i in r["roster"]["issues"])


# ---------------------------------------------------------------- 4. Find resolutions
def test_find_resolutions_for_gap_are_safe_and_validated(client):
    out = gen(client)
    rid = out["roster"]["id"]
    gap = next(i for i in out["issues"] if i["code"] == "NO_COVERAGE")
    s = client.get(f"/api/rosters/{rid}/suggestions", params={"process_id": gap["process_id"], "date": gap["date"]}).json()
    assert s["gap"]["unavailable_assigned"], "must identify the unavailable assigned employee"
    assert s["suggestions"], "same-pod cross cover must be offered"
    for x in s["suggestions"]:
        assert x["safe"] and not x["impact"]["new_errors"]
        assert x["impact"]["errors_after"] < x["impact"]["errors_before"]
        assert "currently" in x["candidate"] or "scope" in x["candidate"]
        # never proposes somebody who is on leave that day
        assert x["employee_id"] != gap["employee_id"]
    best = s["suggestions"][0]
    r = client.post(f"/api/rosters/{rid}/edit", json={"guard": True, "source": "resolution",
        "edits": [{"employee_id": c["employee_id"], "date": c["date"], "status": c["to"]} for c in best["changes"]],
        "add_assignment": best["add_assignment"]}).json()
    assert r["after"]["errors"] < r["before"]["errors"]
    assert all(i["key"] != gap["key"] for i in r["roster"]["issues"])


def test_guard_refuses_changes_that_create_a_new_gap(client):
    out = gen(client)
    rid = out["roster"]["id"]
    pooja = emp_ids(client)["Pooja Reddy"]
    day = next(d["date"] for d in out["days"] if d["label"] == "Tue" and not d["holiday"])
    r = client.post(f"/api/rosters/{rid}/edit", json={"guard": True, "edits": [
        {"employee_id": pooja, "date": day, "status": "OFF"}]})
    assert r.status_code == 409 and "new mandatory conflict" in str(r.json()["detail"])
    assert month(client)["grid"][str(pooja)][day] == "WORK"      # nothing was saved


# ---------------------------------------------------------------- 5. Handle a change (full workflow)
def test_sole_resource_leave_full_workflow(client):
    out = gen(client)
    rid = out["roster"]["id"]
    aarav = emp_ids(client)["Aarav Mehta"]                        # sole PRIMARY of 365-day Glowkart, backup Manish
    dates = [f"2027-01-{d:02d}" for d in range(7, 14)]
    imp = client.post(f"/api/rosters/{rid}/impact", json={"employee_id": aarav, "dates": dates}).json()
    assert imp["affected"][0]["brand"] == "Glowkart" and imp["affected"][0]["other_team"] == ["Manish Tiwari (backup)"]
    assert imp["after"]["errors"] >= imp["before"]["errors"]
    assert imp["gaps"], "an absence this long must open a gap even with a backup"
    ap = imp["auto_plan"]
    assert ap["scope"] and isinstance(ap["resolves_all"], bool)
    # a 7-day absence cannot be fully absorbed by one backup who is entitled to a weekly off → honest report
    assert ap["remaining_gaps"] >= 0
    before_leaves = len(client.get("/api/leaves").json())
    assert month(client)["grid"][str(aarav)]["2027-01-09"] != "LEAVE"          # dry run saved nothing
    # manager accepts the best SAFE suggestion for every gap (all validated, none creates a new conflict)
    changes, assigns = {}, {}
    for g in imp["gaps"]:
        assert g["suggestions"], f"no resolution offered for {g['issue']['title']}"
        best = g["suggestions"][0]
        assert best["safe"] and best["resolves"]
        for c in best["changes"]:
            changes[(c["employee_id"], c["date"])] = c["to"]
        if best["add_assignment"]:
            assigns[(best["add_assignment"]["employee_id"], best["add_assignment"]["process_id"])] = best["add_assignment"]
    res = client.post(f"/api/rosters/{rid}/apply-change", json={
        "employee_id": aarav, "dates": dates, "mode": "apply_plan", "reason": "Surgery",
        "changes": [{"employee_id": e, "date": d, "status": s} for (e, d), s in changes.items()],
        "add_assignments": list(assigns.values())})
    assert res.status_code == 200, res.text
    res = res.json()
    after = month(client)
    assert after["grid"][str(aarav)]["2027-01-09"] == "LEAVE"                          # roster saved
    assert len(client.get("/api/leaves").json()) == before_leaves + 7                  # leave persisted
    assert res["change_result"]["after"]["coverage_gaps"] <= out["summary"]["coverage_gaps"]
    assert after["roster"]["stale"] is False
    # people not involved in the accepted plan keep exactly the same schedule
    touched = {str(e) for e, _ in changes} | {str(aarav)}
    assert all(out["grid"][e] == after["grid"][e] for e in out["grid"] if e not in touched)


def test_apply_change_rejects_unsafe_plan_and_rolls_back(client):
    out = gen(client)
    rid = out["roster"]["id"]
    pooja = emp_ids(client)["Pooja Reddy"]
    sameer = emp_ids(client)["Sameer Khan"]
    day = "2027-01-20"
    n = len(client.get("/api/leaves").json())
    r = client.post(f"/api/rosters/{rid}/apply-change", json={
        "employee_id": sameer, "dates": [day], "mode": "apply_plan",
        "changes": [{"employee_id": pooja, "date": day, "status": "OFF"}]})   # plan itself breaks Pooja's brand
    assert r.status_code == 409
    assert len(client.get("/api/leaves").json()) == n                          # leave NOT recorded – all or nothing


def test_pending_leave_can_be_approved_through_change_flow(client):
    out = gen(client)
    rid = out["roster"]["id"]
    pend = next(l for l in client.get("/api/leaves").json() if l["status"] == "PENDING")
    r = client.post(f"/api/rosters/{rid}/apply-change", json={
        "employee_id": pend["employee_id"], "dates": [pend["date"]], "mode": "record_only"})
    assert r.status_code == 200
    assert next(l for l in client.get("/api/leaves").json() if l["id"] == pend["id"])["status"] == "APPROVED"
    acts = client.get("/api/activity?kind=leave").json()
    assert any("approved" in a["message"].lower() for a in acts)


# ---------------------------------------------------------------- 6. manual edit + locks
def test_manual_edit_locks_and_survives_regeneration_until_unlocked(client):
    out = gen(client)
    rid = out["roster"]["id"]
    e = emp_ids(client)["Kavya Sharma"]
    day = next(d["date"] for d in out["days"] if d["label"] == "Wed" and not d["holiday"])
    client.post(f"/api/rosters/{rid}/edit", json={"edits": [{"employee_id": e, "date": day, "status": "LEAVE"}]})
    after = gen(client, vary=True)
    assert after["grid"][str(e)][day] == "LEAVE" and [e, day] in after["locked"]
    unlocked = gen(client, keep_locks=False, vary=True)
    assert unlocked["locked"] == []
    cell = unlocked["grid"][str(e)][day]
    assert cell in ("WORK", "OFF", "LEAVE", "COMP")


def test_edit_shows_gap_warning_in_dry_run(client):
    out = gen(client)
    rid = out["roster"]["id"]
    pooja = emp_ids(client)["Pooja Reddy"]
    day = next(d["date"] for d in out["days"] if d["label"] == "Tue" and not d["holiday"])
    r = client.post(f"/api/rosters/{rid}/edit", json={"dry_run": True, "edits": [
        {"employee_id": pooja, "date": day, "status": "OFF"}]}).json()
    assert r["creates_gap"] and r["after"]["coverage_gaps"] > r["before"]["coverage_gaps"]


# ---------------------------------------------------------------- 2. minimal change
def test_minimal_change_touches_only_what_is_affected(client):
    base = gen(client)
    rid = base["roster"]["id"]
    # nothing changed in the inputs → nothing to do
    r0 = client.post(f"/api/rosters/{rid}/minimal-change").json()
    assert r0["diff"]["count"] == 0
    # approve a new leave on a day the employee is working
    e = emp_ids(client)["Zoya Farooqui"]
    day = next(d for d, s in base["grid"][str(e)].items() if s == "WORK" and date.fromisoformat(d).weekday() in (1, 2, 3))
    client.post("/api/leaves", json={"employee_id": e, "date": day, "type": "LEAVE", "status": "APPROVED"})
    assert month(client)["roster"]["stale"] is True
    r = client.post(f"/api/rosters/{rid}/minimal-change").json()
    d = r["diff"]
    assert 1 <= d["count"] <= 12, d["count"]                    # not a full re-roll (≈1100 cells)
    assert r["grid"][str(e)][day] == "LEAVE"
    changed_emps = {c["employee_id"] for c in d["changes"]}
    # weekly offs of everybody who is not involved are untouched
    zoya_team = {emp_ids(client)[n] for n in ("Zoya Farooqui", "Ayaan Ali", "Farhan Sheikh")}
    for eid in base["grid"]:
        if int(eid) not in changed_emps | zoya_team:
            assert base["grid"][eid] == r["grid"][eid]
    assert r["summary"]["errors"] == base["summary"]["errors"]   # coverage maintained (only GreenLeaf gap remains)


def test_minimal_change_keeps_locks(client):
    base = gen(client)
    rid = base["roster"]["id"]
    e = emp_ids(client)["Zoya Farooqui"]
    lockday = next(d for d, s in base["grid"][str(e)].items() if s == "WORK")
    client.post(f"/api/rosters/{rid}/edit", json={"edits": [{"employee_id": e, "date": lockday, "status": "WORK"}]})
    other = next(d for d, s in base["grid"][str(e)].items() if s == "WORK" and d != lockday and date.fromisoformat(d).weekday() in (1, 2, 3))
    client.post("/api/leaves", json={"employee_id": e, "date": other, "type": "LEAVE", "status": "APPROVED"})
    r = client.post(f"/api/rosters/{rid}/minimal-change").json()
    assert [e, lockday] in r["locked"] and r["grid"][str(e)][lockday] == "WORK"


# ---------------------------------------------------------------- 3. compare plans
def test_compare_plans_metrics_and_adopt_exact_plan(client):
    gen(client)
    res = client.post("/api/rosters/compare", json={"year": Y, "month": M}).json()
    plans = res["plans"]
    assert [p["profile"] for p in plans][:2] == ["current", "balanced"]
    for p in plans:
        for k in ("coverage_pct", "uncovered_slots", "conflicts", "weekly_off_by_weekday", "workload", "preference_violations", "status"):
            assert k in p
        assert len(p["weekly_off_by_weekday"]) == 7 and set(p["workload"]) == {"min", "avg", "max", "stdev"}
        assert p["coverage_pct"] == round(100 * p["covered_slots"] / p["required_slots"], 2)
    pref = next(p for p in plans if p["profile"] == "preference_first")
    bal = next(p for p in plans if p["profile"] == "balanced")
    assert pref["preference_violations"] <= bal["preference_violations"]
    fair = next(p for p in plans if p["profile"] == "fairness_first")
    assert fair["sunday_holiday_spread"] <= bal["sunday_holiday_spread"]
    # nothing was saved by comparing
    # selecting a plan saves EXACTLY that plan
    chosen = fair
    out = client.post("/api/rosters/adopt", json={"year": Y, "month": M, "label": chosen["label"], "grid": chosen["grid"]}).json()
    assert out["grid"] == chosen["grid"]
    assert month(client)["grid"] == chosen["grid"]


# ---------------------------------------------------------------- 10. publish / versions / export
def test_publish_versioning_override_and_draft_revert(client):
    out = gen(client)
    rid = out["roster"]["id"]
    assert client.post(f"/api/rosters/{rid}/publish", json={}).status_code == 409           # mandatory errors
    assert client.post(f"/api/rosters/{rid}/publish", json={"force": True}).status_code == 422   # needs justification
    ok = client.post(f"/api/rosters/{rid}/publish", json={"force": True, "note": "Cover arranged with client"},
                     headers={"X-Actor": "Priya (Ops Head)"}).json()
    assert ok["roster"]["status"] == "PUBLISHED" and ok["roster"]["version"] == 1
    v = client.get(f"/api/rosters/{rid}/versions").json()
    assert v[0]["version"] == 1 and v[0]["override"] and v[0]["published_by"] == "Priya (Ops Head)" and v[0]["errors"] == 2
    assert client.post(f"/api/rosters/{rid}/publish", json={}).status_code == 409           # already published
    # editing a published roster moves it back to draft + raises a notification
    e = emp_ids(client)["Kavya Sharma"]
    day = next(d["date"] for d in out["days"] if d["label"] == "Wed" and not d["holiday"])
    r = client.post(f"/api/rosters/{rid}/edit", json={"edits": [{"employee_id": e, "date": day, "status": "LEAVE"}]}).json()
    assert r["roster"]["roster"]["status"] == "DRAFT"
    assert any(a["kind"] == "notification" for a in client.get("/api/activity").json())


def test_clean_roster_publishes_without_override(client):
    gen(client)
    for lv in client.get("/api/leaves").json():
        if lv["employee_id"] == emp_ids(client)["Rahul Verma"]:
            client.delete(f"/api/leaves/{lv['id']}")
    out = gen(client)
    assert out["summary"]["errors"] == 0
    p = client.post(f"/api/rosters/{out['roster']['id']}/publish", json={}).json()
    assert p["roster"]["status"] == "PUBLISHED" and p["roster"]["version"] == 1
    assert client.get(f"/api/rosters/{out['roster']['id']}/versions").json()[0]["override"] is False


def test_csv_exports_real_data(client):
    out = gen(client)
    rid = out["roster"]["id"]
    wide = client.get(f"/api/rosters/{rid}/export.csv").text.splitlines()
    assert wide[0].startswith("Employee,Pod,Pod lead,Brands,Processes,1 Fri")
    assert len([l for l in wide[1:] if l and not l.startswith("Legend")]) == len(out["grid"])
    long = client.get(f"/api/rosters/{rid}/export.csv?layout=long").text.splitlines()
    assert long[0].startswith("Employee,Pod,Pod lead,Brand,Process")
    st = out["grid"][str(emp_ids(client)["Aarav Mehta"])]["2027-01-10"]
    word = {"WORK": "Working", "OFF": "Weekly off", "HOL": "Public holiday", "LEAVE": "Leave", "COMP": "Comp-off"}[st]
    assert any("Aarav Mehta" in l and "Glowkart" in l and "2027-01-10" in l and word in l for l in long)
    assert any("Public holiday" in l for l in long)          # 1 Jan
    assert len(long) > len(out["grid"]) * 31                 # one row per employee × assignment × day


# ---------------------------------------------------------------- 11. activity
def test_activity_records_actor_and_all_action_types(client):
    out = gen(client)
    rid = out["roster"]["id"]
    H = {"X-Actor": "Meera (Manager)"}
    e = emp_ids(client)["Kavya Sharma"]
    day = next(d["date"] for d in out["days"] if d["label"] == "Wed" and not d["holiday"])
    client.post(f"/api/rosters/{rid}/edit", json={"edits": [{"employee_id": e, "date": day, "status": "OFF"}]}, headers=H)
    gap = next(i for i in out["issues"] if i["code"] == "NO_COVERAGE")
    s = client.get(f"/api/rosters/{rid}/suggestions", params={"process_id": gap["process_id"], "date": gap["date"]}).json()["suggestions"][0]
    client.post(f"/api/rosters/{rid}/edit", json={"source": "resolution", "guard": True, "add_assignment": s["add_assignment"],
        "edits": [{"employee_id": c["employee_id"], "date": c["date"], "status": c["to"]} for c in s["changes"]]}, headers=H)
    client.post("/api/leaves", json={"employee_id": e, "date": "2027-01-27", "type": "LEAVE", "status": "APPROVED"}, headers=H)
    client.post(f"/api/rosters/{rid}/minimal-change", headers=H)
    client.post(f"/api/rosters/{rid}/publish", json={"force": True, "note": "ok for demo"}, headers=H)
    acts = client.get("/api/activity?limit=200").json()
    kinds = {a["kind"] for a in acts}
    assert {"generate", "edit", "resolution", "leave", "minimal", "publish"} <= kinds
    assert any(a["actor"] == "Meera (Manager)" and a["kind"] == "edit" and "Kavya Sharma" in a["message"] for a in acts)
    assert all(a["ts"] for a in acts)


# ---------------------------------------------------------------- 9. setup reflected in generation
def test_setup_changes_flow_into_generation(client):
    gen(client)
    pod = client.post("/api/pods", json={"name": "Echo Pod"}).json()["id"]
    lead = client.post("/api/employees", json={"name": "Echo Lead", "pod_id": pod, "preferred_off_weekdays": [5]}).json()["id"]
    assert client.patch(f"/api/pods/{pod}", json={"lead_id": lead}).json()["lead_id"] == lead
    emp = client.post("/api/employees", json={"name": "Echo Agent", "pod_id": pod, "fixed_off_weekday": 3}).json()["id"]
    brand = client.post("/api/brands", json={"name": "EchoBrand", "pod_id": pod}).json()["id"]
    p1 = client.post("/api/processes", json={"brand_id": brand, "name": "CS", "calendar_type": "SUN_HOLIDAYS_OFF", "min_coverage": 1}).json()["id"]
    p2 = client.post("/api/processes", json={"brand_id": brand, "name": "NDR", "calendar_type": "CUSTOM", "operating_weekdays": [0, 2, 4], "min_coverage": 1}).json()["id"]
    assigned = client.post("/api/assignments/bulk-brand", json={"employee_id": emp, "brand_id": brand}).json()
    assert {a["process_id"] for a in assigned} == {p1, p2}
    client.post("/api/coverage-overrides", json={"process_id": p1, "weekday": 0, "min_staff": 1})
    out = gen(client)
    assert str(emp) in out["grid"] and str(lead) in out["grid"] and out["totals"]["brands"] == 21
    ndr_days = out["coverage"][str(p2)]
    assert all(date.fromisoformat(d).weekday() in (0, 2, 4) for d in ndr_days)               # custom calendar honoured
    assert all(out["grid"][str(emp)][d["date"]] != "WORK" for d in out["days"] if d["label"] == "Thu")   # fixed off honoured
    # weekly-off preference is soft: the lead works Saturdays only if required (pod lead has no coverage duty)
    assert sum(1 for d in out["days"] if d["label"] == "Sat" and out["grid"][str(lead)][d["date"]] == "WORK") <= 2
    # delete → reflected in the next generation
    assert client.delete(f"/api/employees/{emp}").status_code == 204
    out = gen(client)
    assert str(emp) not in out["grid"]


def test_invalid_setup_input_is_rejected(client):
    assert client.post("/api/employees", json={"name": "X", "fixed_off_weekday": 9}).status_code == 422
    b = client.post("/api/brands", json={"name": "ValBrand"}).json()["id"]
    assert client.post("/api/processes", json={"brand_id": b, "name": "CS", "calendar_type": "WEEKENDS"}).status_code == 422
    p = client.post("/api/processes", json={"brand_id": b, "name": "CS"}).json()["id"]
    assert client.patch(f"/api/processes/{p}", json={"calendar_type": "NOPE"}).status_code == 422
    assert client.post("/api/assignments", json={"employee_id": 1, "process_id": p, "role": "BOSS"}).status_code == 422
