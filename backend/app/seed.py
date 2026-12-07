"""Realistic sample dataset: 36 employees · 20 brands · 4 pods · 5 floaters.

Staffing mix (matches the brief):
  * 16 of 20 brands (80%) are run by ONE dedicated employee who handles every process of the brand
  * 4 brands (20%) have 2–3 employees; some split processes (CS / ACC / NDR), some overlap on a process
  * 5 "floater" employees are BACKUP resources for single-resource brands that run 7 days a week
    (a lone employee cannot cover a 365-day process without a backup)
  * 4 pod leads oversee the pods (they are on the roster too)

ASSUMPTIONS (also in README): weekly off = 1 day per week; max 6 consecutive working days; a working
employee covers every process they are assigned to in a brand; public holidays are an illustrative
Indian list (editable in Setup → Holidays).
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as M

C365, DAILY, SUNOFF = "365", "DAILY_EXCEPT_HOLIDAYS", "SUN_HOLIDAYS_OFF"

POD_NAMES = ["Alpha Pod", "Bravo Pod", "Charlie Pod", "Delta Pod"]
LEADS = {"Alpha Pod": "Anita Desai", "Bravo Pod": "Vikram Rao",
         "Charlie Pod": "Sneha Kulkarni", "Delta Pod": "Imran Qureshi"}

# brand, pod, employee, [(process, calendar)], backup floater (or None)
SINGLE = [
    ("Glowkart",          "Alpha Pod",   "Aarav Mehta",   [("Customer Support", C365)], "Manish Tiwari"),
    ("PetNest",           "Alpha Pod",   "Diya Nair",     [("Customer Support", DAILY), ("Abandoned Cart", DAILY)], "Harini Nambiar"),
    ("BrewBox Coffee",    "Alpha Pod",   "Kabir Singh",   [("Customer Support", SUNOFF), ("Retention", SUNOFF)], None),
    ("FitFuel",           "Alpha Pod",   "Ishaan Gupta",  [("Customer Support", C365), ("NDR", C365)], "Manish Tiwari"),
    ("Saffron Spice Co",  "Bravo Pod",   "Riya Kapoor",   [("Customer Support", SUNOFF), ("Abandoned Cart", SUNOFF)], None),
    ("TinyTots",          "Bravo Pod",   "Neha Joshi",    [("Customer Support", DAILY), ("NDR", DAILY), ("Abandoned Cart", DAILY)], "Lakshmi Iyer"),
    ("Aurora Jewels",     "Bravo Pod",   "Tara Menon",    [("Customer Support", C365)], "Lakshmi Iyer"),
    ("GreenLeaf Tea",     "Bravo Pod",   "Rahul Verma",   [("Customer Support", SUNOFF)], None),
    ("Bolt Mobility",     "Charlie Pod", "Sameer Khan",   [("Customer Support", C365), ("NDR", DAILY)], "Gaurav Bhatia"),
    ("PureNest Bedding",  "Charlie Pod", "Pooja Reddy",   [("Customer Support", SUNOFF), ("Abandoned Cart", SUNOFF), ("Retention", SUNOFF)], None),
    ("Zesty Snacks",      "Charlie Pod", "Karan Malhotra",[("Customer Support", DAILY)], "Gaurav Bhatia"),
    ("Velvet Beauty",     "Charlie Pod", "Anjali Rao",    [("Customer Support", SUNOFF), ("NDR", SUNOFF)], None),
    ("Orbit Gadgets",     "Delta Pod",   "Yash Patel",    [("Customer Support", C365)], "Farah Siddiqui"),
    ("Wanderlust Luggage","Delta Pod",   "Simran Kaur",   [("Customer Support", DAILY), ("Abandoned Cart", DAILY)], "Farah Siddiqui"),
    ("Mellow Candles",    "Delta Pod",   "Rohan Das",     [("Customer Support", SUNOFF)], None),
    ("HerbalHeal",        "Delta Pod",   "Divya Pillai",  [("Customer Support", C365), ("Retention", DAILY)], "Harini Nambiar"),
]
# Floaters (backup resources, one brand per day)
FLOATERS = {"Manish Tiwari": "Alpha Pod", "Harini Nambiar": "Alpha Pod", "Lakshmi Iyer": "Bravo Pod",
            "Gaurav Bhatia": "Charlie Pod", "Farah Siddiqui": "Delta Pod"}

# Multi-employee brands: brand, pod, {process: (calendar, min_coverage, [(employee, role)], {weekday: min})}
MULTI = [
    ("Lumina Skincare", "Alpha Pod", {
        "Customer Support": (C365, 1, ["Sana Iyer", "Rohit Bansal"], {0: 2, 5: 2}),   # two people on Mon & Sat peaks
        "Abandoned Cart":   (SUNOFF, 1, ["Meera Shah"], {}),
        "NDR":              (DAILY, 1, ["Rohit Bansal", "Meera Shah"], {}),             # shared process
    }),
    ("UrbanStride Footwear", "Bravo Pod", {
        "Customer Support": (SUNOFF, 1, ["Kavya Sharma"], {}),
        "Abandoned Cart":   (SUNOFF, 1, ["Nikhil Chopra"], {}),
        "NDR":              (SUNOFF, 1, ["Kavya Sharma", "Nikhil Chopra"], {}),
    }),
    ("Verdant Organics", "Charlie Pod", {
        "Customer Support": (C365, 1, ["Isha Bhatt", "Dev Anand", "Tanvi Jain"], {6: 2}),  # 2 people on Sundays
        "Retention":        (SUNOFF, 1, ["Dev Anand", "Tanvi Jain"], {}),
    }),
    ("Nomad Gear", "Delta Pod", {
        "Customer Support": (DAILY, 1, ["Ayaan Ali", "Zoya Farooqui"], {}),
        "NDR":              (C365, 1, ["Zoya Farooqui", "Farhan Sheikh"], {}),
        "Abandoned Cart":   (SUNOFF, 1, ["Farhan Sheikh"], {}),
    }),
]
MULTI_EMP_POD = {"Sana Iyer": "Alpha Pod", "Rohit Bansal": "Alpha Pod", "Meera Shah": "Alpha Pod",
                 "Kavya Sharma": "Bravo Pod", "Nikhil Chopra": "Bravo Pod",
                 "Isha Bhatt": "Charlie Pod", "Dev Anand": "Charlie Pod", "Tanvi Jain": "Charlie Pod",
                 "Ayaan Ali": "Delta Pod", "Zoya Farooqui": "Delta Pod", "Farhan Sheikh": "Delta Pod"}

# a few realistic preferences / fixed rules  (weekday: 0=Mon … 6=Sun)
PREF_OFF = {"Aarav Mehta": [6], "Diya Nair": [5], "Riya Kapoor": [2], "Tara Menon": [6], "Sana Iyer": [6],
            "Isha Bhatt": [5], "Zoya Farooqui": [6], "Dev Anand": [4], "Manish Tiwari": [6]}
FIXED_OFF = {"Tara Menon": 6, "Yash Patel": 2}   # Sun / Wed fixed weekly off (HARD rule; both have a backup floater)

HOLIDAYS = [  # (month, day, name) — recurring fixed-date sample holidays
    (1, 1, "New Year's Day"), (1, 26, "Republic Day"), (5, 1, "Labour Day"), (8, 15, "Independence Day"),
    (10, 2, "Gandhi Jayanti"), (12, 25, "Christmas"),
]
EXTRA_HOLIDAYS = {2026: [(3, 4, "Holi"), (10, 20, "Dussehra"), (11, 8, "Diwali")],
                  2027: [(3, 22, "Holi"), (11, 1, "Diwali")]}


def demo_month(today: date | None = None) -> tuple[int, int]:
    t = today or date.today()
    return (t.year + 1, 1) if t.month == 12 else (t.year, t.month + 1)


def seed(db: Session, today: date | None = None) -> dict:
    if db.scalar(select(M.Employee.id).limit(1)):
        return {"seeded": False}
    t = today or date.today()
    pods = {n: M.Pod(name=n) for n in POD_NAMES}
    db.add_all(pods.values())
    db.flush()

    emps: dict[str, M.Employee] = {}

    def emp(name, pod, **kw):
        e = M.Employee(name=name, pod_id=pods[pod].id, email=name.lower().replace(" ", ".") + "@example.com",
                       preferred_off_weekdays=PREF_OFF.get(name, []), fixed_off_weekday=FIXED_OFF.get(name), **kw)
        db.add(e)
        emps[name] = e
        return e

    for pod, lead in LEADS.items():
        emp(lead, pod, notes="Pod lead")
    for brand, pod, name, _, _ in SINGLE:
        emp(name, pod)
    for name, pod in FLOATERS.items():
        emp(name, pod, max_concurrent_brands=1, notes="Floater / backup resource")
    for name, pod in MULTI_EMP_POD.items():
        emp(name, pod)
    db.flush()
    for pod, lead in LEADS.items():
        pods[pod].lead_id = emps[lead].id

    def make_process(brand, pname, cal, min_cov=1, overrides=None):
        p = M.Process(brand_id=brand.id, name=pname, calendar_type=cal, min_coverage=min_cov,
                      shift_start="09:00", shift_end="18:00" if cal != C365 else "20:00")
        db.add(p)
        db.flush()
        for wd, n in (overrides or {}).items():
            db.add(M.CoverageOverride(process_id=p.id, weekday=wd, min_staff=n, note="Peak-day staffing"))
        return p

    for brand_name, pod, name, procs, backup in SINGLE:
        b = M.Brand(name=brand_name, pod_id=pods[pod].id)
        db.add(b)
        db.flush()
        for pname, cal in procs:
            p = make_process(b, pname, cal)
            db.add(M.Assignment(employee_id=emps[name].id, process_id=p.id, role="PRIMARY"))
            if backup:
                db.add(M.Assignment(employee_id=emps[backup].id, process_id=p.id, role="BACKUP", allocation_pct=25))

    for brand_name, pod, procs in MULTI:
        b = M.Brand(name=brand_name, pod_id=pods[pod].id)
        db.add(b)
        db.flush()
        for pname, (cal, mc, team, ovr) in procs.items():
            p = make_process(b, pname, cal, mc, ovr)
            for n in team:
                db.add(M.Assignment(employee_id=emps[n].id, process_id=p.id, role="PRIMARY",
                                    allocation_pct=100 if len(team) == 1 else 50))

    for y in {t.year - 1, t.year, t.year + 1, t.year + 2}:
        for m_, d_, n in HOLIDAYS + EXTRA_HOLIDAYS.get(y, []):
            db.add(M.Holiday(date=date(y, m_, d_), name=n))
    db.flush()

    # ---- planned leave for the demo month ------------------------------------------------------
    y, mo = demo_month(t)
    hol = {date(y, m_, d_) for m_, d_, _ in HOLIDAYS + EXTRA_HOLIDAYS.get(y, [])}

    def pick(start_day: int, n: int, weekdays=(1, 2, 3, 4)) -> list[date]:
        d, out = date(y, mo, start_day), []
        while len(out) < n:
            if d.weekday() in weekdays and d not in hol and d.month == mo:
                out.append(d)
            d += timedelta(days=1)
            if d.month != mo:
                break
        return out

    def leave(name, days, typ="LEAVE", status="APPROVED", reason=None):
        for d in days:
            db.add(M.Leave(employee_id=emps[name].id, date=d, type=typ, status=status, reason=reason))

    leave("Sana Iyer", pick(5, 2), reason="Family function")
    leave("Isha Bhatt", pick(7, 3), reason="Vacation")
    leave("Aarav Mehta", pick(19, 1), reason="Medical appointment")
    leave("Diya Nair", pick(13, 2), reason="Personal")
    leave("Dev Anand", pick(20, 1), "COMP_OFF", reason="Worked last Sunday")
    leave("Yash Patel", pick(14, 2), reason="Wedding")
    leave("Karan Malhotra", pick(26, 1), reason="Personal")
    leave("Zoya Farooqui", pick(9, 1), reason="Exam")
    leave("Tanvi Jain", pick(21, 2), status="PENDING", reason="Awaiting approval")
    # GreenLeaf Tea is a single-resource brand WITHOUT a backup — this leave creates a real, unresolvable
    # coverage gap that the app must flag (and offer cross-cover options for).
    leave("Rahul Verma", pick(12, 2, weekdays=(0, 1, 2, 3, 4, 5)), reason="Family emergency")

    db.add(M.ActivityLog(kind="config", message="Sample dataset loaded (36 employees, 20 brands, 4 pods)."))
    db.commit()
    return {"seeded": True, "demo_month": f"{y}-{mo:02d}"}
