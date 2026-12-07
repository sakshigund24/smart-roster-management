def gen(client, **kw):
    r = client.post("/api/rosters/generate", json={"year": 2027, "month": 1, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_reference_and_crud(client):
    ref = client.get("/api/reference").json()
    assert len(ref["employees"]) >= 30 and len(ref["brands"]) == 20
    r = client.post("/api/brands", json={"name": "NewBrand Co"})
    assert r.status_code == 201
    bid = r.json()["id"]
    p = client.post("/api/processes", json={"brand_id": bid, "name": "Customer Support", "calendar_type": "365"})
    assert p.status_code == 201
    assert client.post("/api/brands", json={"name": "NewBrand Co"}).status_code == 409
    assert client.patch(f"/api/processes/{p.json()['id']}", json={"min_coverage": 2}).json()["min_coverage"] == 2
    assert client.delete(f"/api/brands/{bid}").status_code == 204


def test_generate_view_and_new_brand_without_code_changes(client):
    out = gen(client)
    assert out["summary"]["coverage_gaps"] == 2 and len(out["grid"]) >= 30
    # a manager adds a new brand + process + employee; roster picks them up on regeneration
    bid = client.post("/api/brands", json={"name": "Fresh Brand"}).json()["id"]
    pid = client.post("/api/processes", json={"brand_id": bid, "name": "CS", "calendar_type": "SUN_HOLIDAYS_OFF"}).json()["id"]
    eid = client.post("/api/employees", json={"name": "New Hire"}).json()["id"]
    client.post("/api/assignments", json={"employee_id": eid, "process_id": pid})
    assert client.get("/api/rosters/by-month/2027/1").json()["roster"]["stale"] is True
    out = gen(client)
    assert str(eid) in out["grid"] and str(pid) in out["coverage"]


def test_edit_validates_impact_and_dry_run(client):
    out = gen(client)
    rid = out["roster"]["id"]
    emp = next(e for e in client.get("/api/reference").json()["employees"] if e["name"] == "Pooja Reddy")["id"]
    day = next(d["date"] for d in out["days"] if d["label"] == "Tue" and not d["holiday"])
    dry = client.post(f"/api/rosters/{rid}/edit", json={"dry_run": True, "edits": [
        {"employee_id": emp, "date": day, "status": "OFF"}]}).json()
    assert dry["applied"] is False
    assert any(i["code"] == "NO_COVERAGE" for i in dry["new_issues"])   # sole resource off -> gap
    assert client.get("/api/rosters/by-month/2027/1").json()["grid"][str(emp)][day] == "WORK"  # not saved
    real = client.post(f"/api/rosters/{rid}/edit", json={"edits": [
        {"employee_id": emp, "date": day, "status": "OFF"}]}).json()
    assert real["roster"]["grid"][str(emp)][day] == "OFF"
    assert [emp, day] in real["roster"]["locked"]


def test_publish_gate_and_override(client):
    rid = gen(client)["roster"]["id"]
    assert client.post(f"/api/rosters/{rid}/publish", json={}).status_code == 409
    ok = client.post(f"/api/rosters/{rid}/publish", json={"force": True, "note": "GreenLeaf cover arranged offline"})
    assert ok.json()["roster"]["status"] == "PUBLISHED"
    assert any(a["kind"] == "publish" for a in client.get("/api/activity").json())


def test_change_after_generation_impact_and_apply(client):
    out = gen(client)
    rid = out["roster"]["id"]
    emps = {e["name"]: e["id"] for e in client.get("/api/reference").json()["employees"]}
    days = [d["date"] for d in out["days"] if d["label"] == "Thu"][:1] + [d["date"] for d in out["days"] if d["label"] == "Fri"][:1]
    imp = client.post(f"/api/rosters/{rid}/impact", json={"employee_id": emps["Pooja Reddy"], "dates": days}).json()
    assert imp["gaps"] or imp["after"]["errors"] > imp["before"]["errors"] - 1
    assert imp["auto_plan"] is not None
    # the single-resource brand has no backup, so auto-resolve cannot fully fix it -> must stay flagged
    applied = client.post(f"/api/rosters/{rid}/apply-change", json={
        "employee_id": emps["Pooja Reddy"], "dates": days, "mode": "auto_resolve"}).json()
    assert applied["summary"]["coverage_gaps"] >= 2
    assert applied["grid"][str(emps["Pooja Reddy"])][days[0]] in ("LEAVE", "OFF", "HOL")


def test_export_and_compare(client):
    rid = gen(client)["roster"]["id"]
    csv = client.get(f"/api/rosters/{rid}/export.csv")
    assert csv.status_code == 200 and "Employee,Pod" in csv.text
    cmp = client.post("/api/rosters/compare", json={"year": 2027, "month": 1}).json()["plans"]
    assert len(cmp) == 4 and all("coverage_pct" in c for c in cmp)