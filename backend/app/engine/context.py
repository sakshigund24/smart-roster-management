"""Pure-Python snapshot of everything the scheduling engine needs for one month.

The engine never touches the database: `loader.build_context` copies the data into this
structure, so the solver / validator / suggestion code is easy to unit-test.
"""
from __future__ import annotations

import calendar
import copy
import math
from dataclasses import dataclass, field
from datetime import date, timedelta

WORK, OFF, HOL, LEAVE, COMP = "WORK", "OFF", "HOL", "LEAVE", "COMP"
NON_WORK = {OFF, HOL, LEAVE, COMP}
ALL_STATUSES = [WORK, OFF, HOL, LEAVE, COMP]

CAL_365 = "365"
CAL_DAILY = "DAILY_EXCEPT_HOLIDAYS"
CAL_SUN_HOL_OFF = "SUN_HOLIDAYS_OFF"
CAL_CUSTOM = "CUSTOM"
CALENDAR_LABELS = {
    CAL_365: "365 days (incl. Sundays & holidays)",
    CAL_DAILY: "Every day except public holidays",
    CAL_SUN_HOL_OFF: "Mon–Sat, Sundays & holidays off",
    CAL_CUSTOM: "Custom weekdays",
}
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@dataclass
class EmpD:
    id: int
    name: str
    pod_id: int | None
    weekly_offs: int = 1
    max_consecutive: int = 6
    fixed_off: int | None = None
    pref_off: list = field(default_factory=list)
    cap: int = 2
    shift_start: str = "09:00"
    shift_end: str = "21:00"


@dataclass
class ProcD:
    id: int
    brand_id: int
    name: str
    calendar_type: str
    weekdays: set
    on_holidays: bool
    min_cov: int
    shift_start: str = "09:00"
    shift_end: str = "18:00"


@dataclass
class AssignD:
    employee_id: int
    process_id: int
    role: str = "PRIMARY"
    allocation: int = 100


@dataclass
class LeaveD:
    type: str          # LEAVE | COMP_OFF | SICK
    status: str        # APPROVED | PENDING | REJECTED

    @property
    def cell_status(self) -> str:
        return COMP if self.type == "COMP_OFF" else LEAVE


@dataclass
class OverrideD:
    process_id: int
    weekday: int | None
    on_date: date | None
    min_staff: int


@dataclass
class Ctx:
    year: int
    month: int
    emps: dict
    procs: dict
    brands: dict            # id -> {"name", "pod_id"}
    pods: dict              # id -> {"name", "lead_id"}
    assigns: list
    holidays: dict          # date -> name
    leaves: dict            # (emp_id, date) -> LeaveD
    overrides: list
    days: list = field(default_factory=list)
    cache: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.days:
            n = calendar.monthrange(self.year, self.month)[1]
            self.days = [date(self.year, self.month, i) for i in range(1, n + 1)]
        self._index()

    def _index(self):
        self.proc_emps: dict[int, list] = {p: [] for p in self.procs}
        self.emp_procs: dict[int, list] = {e: [] for e in self.emps}
        for a in self.assigns:
            if a.process_id in self.procs and a.employee_id in self.emps:
                self.proc_emps[a.process_id].append((a.employee_id, a.role))
                self.emp_procs[a.employee_id].append((a.process_id, a.role))
        self._ovr_date: dict = {}
        self._ovr_wd: dict = {}
        for o in self.overrides:
            if o.on_date is not None:
                self._ovr_date[(o.process_id, o.on_date)] = o.min_staff
            elif o.weekday is not None:
                self._ovr_wd[(o.process_id, o.weekday)] = o.min_staff
        # Mon–Sun blocks that intersect the month
        weeks, cur = [], []
        for d in self.days:
            if cur and d.weekday() == 0:
                weeks.append(cur)
                cur = []
            cur.append(d)
        if cur:
            weeks.append(cur)
        self.weeks = weeks
        self.week_of = {d: i for i, w in enumerate(weeks) for d in w}

    # ------------------------------------------------------------------ calendars
    def is_holiday(self, d: date) -> bool:
        return d in self.holidays

    def operates(self, pid: int, d: date) -> bool:
        p = self.procs[pid]
        h = self.is_holiday(d)
        if p.calendar_type == CAL_365:
            return True
        if p.calendar_type == CAL_DAILY:
            return not h
        if p.calendar_type == CAL_SUN_HOL_OFF:
            return d.weekday() != 6 and not h
        return d.weekday() in p.weekdays and (p.on_holidays or not h)

    def required(self, pid: int, d: date) -> int:
        """Minimum headcount the client needs on this process on this day (0 if it doesn't operate)."""
        if not self.operates(pid, d):
            return 0
        if (pid, d) in self._ovr_date:
            return self._ovr_date[(pid, d)]
        if (pid, d.weekday()) in self._ovr_wd:
            return self._ovr_wd[(pid, d.weekday())]
        return self.procs[pid].min_cov

    def op_days_per_week(self, pid: int) -> int:
        """How many weekdays (out of 7) the process can operate (ignores holidays)."""
        return sum(1 for wd in range(7) if self._wd_operates(pid, wd))

    def _wd_operates(self, pid: int, wd: int) -> bool:
        p = self.procs[pid]
        if p.calendar_type in (CAL_365, CAL_DAILY):
            return True
        if p.calendar_type == CAL_SUN_HOL_OFF:
            return wd != 6
        return wd in p.weekdays

    # ------------------------------------------------------------------ employees
    def workable(self, eid: int, d: date) -> bool:
        """Is there any reason for this employee to be rostered at all on d (structural availability)?

        An employee can work on a day if at least one process they are assigned to operates that day.
        Employees with no assignments (e.g. pod leads) follow a default Mon–Sat, no-holiday calendar.
        """
        procs = self.emp_procs.get(eid, [])
        if not procs:
            return d.weekday() != 6 and not self.is_holiday(d)
        return any(self.operates(pid, d) for pid, _ in procs)

    def approved_leave(self, eid: int, d: date):
        lv = self.leaves.get((eid, d))
        return lv if lv and lv.status == "APPROVED" else None

    def pending_leave(self, eid: int, d: date) -> bool:
        lv = self.leaves.get((eid, d))
        return bool(lv and lv.status == "PENDING")

    def max_work_in_block(self, e: EmpD, n_days: int) -> int:
        full = 7 - e.weekly_offs
        if n_days >= 7:
            return full
        return min(n_days, math.ceil(n_days * full / 7))

    def non_work_label(self, eid: int, d: date) -> str:
        lv = self.approved_leave(eid, d)
        if lv:
            return lv.cell_status
        return HOL if self.is_holiday(d) else OFF

    def window(self, pid: int) -> tuple:
        """Shift window of a process in minutes from midnight."""
        p = self.procs[pid]
        return (_mins(p.shift_start), _mins(p.shift_end))

    def brand_of(self, pid: int) -> int:
        return self.procs[pid].brand_id

    def proc_label(self, pid: int) -> str:
        p = self.procs[pid]
        return f"{self.brands[p.brand_id]['name']} · {p.name}"

    def fork(self) -> "Ctx":
        """Cheap copy used for what-if analysis (leaves / assignments can be altered)."""
        c = copy.copy(self)
        c.assigns = list(self.assigns)
        c.leaves = dict(self.leaves)
        c.cache = {}
        c._index()
        return c

    def add_assignment(self, a: AssignD):
        self.assigns.append(a)
        self.cache = {}
        self._index()

    def add_leave(self, eid: int, d: date, type_: str = "LEAVE", status: str = "APPROVED"):
        self.leaves[(eid, d)] = LeaveD(type_, status)
        self.cache = {}


def _mins(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def windows_overlap(a: tuple, b: tuple) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def working_set(ctx: Ctx, cells: dict, d: date) -> frozenset:
    return frozenset(e for e in ctx.emps if cells.get((e, d)) == WORK)


def date_range(a: date, b: date):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)