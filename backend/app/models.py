"""Relational data model.

Pod 1──* Employee 1──* Assignment *──1 Process *──1 Brand
                 │                        └──* CoverageOverride
                 ├──* Leave (planned leave / comp-off / sick, with approval status)
Holiday (company calendar)
Roster 1──* RosterEntry (one row per employee per day)
ActivityLog (audit trail + "notifications" feed)
"""
from datetime import date, datetime

from sqlalchemy import (JSON, Boolean, Date, DateTime, ForeignKey, Integer, String,
                        Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Pod(Base):
    __tablename__ = "pods"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    # Pod lead is itself an employee (and appears on the roster).
    lead_id: Mapped[int | None] = mapped_column(
        ForeignKey("employees.id", use_alter=True, name="fk_pod_lead", ondelete="SET NULL"),
        nullable=True)


class Employee(Base):
    __tablename__ = "employees"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    pod_id: Mapped[int | None] = mapped_column(ForeignKey("pods.id", ondelete="SET NULL"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # --- scheduling rules (all configurable per employee) ---
    weekly_offs: Mapped[int] = mapped_column(Integer, default=1)            # rest days owed per week
    max_consecutive_days: Mapped[int] = mapped_column(Integer, default=6)
    fixed_off_weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 0=Mon..6=Sun, HARD rule
    preferred_off_weekdays: Mapped[list] = mapped_column(JSON, default=list)       # SOFT preference
    max_concurrent_brands: Mapped[int] = mapped_column(Integer, default=2)  # how many brands one person can serve in a day
    shift_start: Mapped[str] = mapped_column(String(5), default="09:00")
    shift_end: Mapped[str] = mapped_column(String(5), default="21:00")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    assignments: Mapped[list["Assignment"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan")
    leaves: Mapped[list["Leave"]] = relationship(cascade="all, delete-orphan")
    entries: Mapped[list["RosterEntry"]] = relationship(cascade="all, delete-orphan")


class Brand(Base):
    __tablename__ = "brands"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    pod_id: Mapped[int | None] = mapped_column(ForeignKey("pods.id", ondelete="SET NULL"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    processes: Mapped[list["Process"]] = relationship(back_populates="brand", cascade="all, delete-orphan")


class Process(Base):
    """A process (CS, ACC, NDR, Retention...) run for one brand. Has its own operating calendar."""
    __tablename__ = "processes"
    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brands.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    # 365 | DAILY_EXCEPT_HOLIDAYS | SUN_HOLIDAYS_OFF | CUSTOM
    calendar_type: Mapped[str] = mapped_column(String(40), default="DAILY_EXCEPT_HOLIDAYS")
    operating_weekdays: Mapped[list] = mapped_column(JSON, default=list)  # only used by CUSTOM
    operates_on_holidays: Mapped[bool] = mapped_column(Boolean, default=False)  # only used by CUSTOM
    min_coverage: Mapped[int] = mapped_column(Integer, default=1)
    shift_start: Mapped[str] = mapped_column(String(5), default="09:00")
    shift_end: Mapped[str] = mapped_column(String(5), default="18:00")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    brand: Mapped[Brand] = relationship(back_populates="processes")
    assignments: Mapped[list["Assignment"]] = relationship(back_populates="process", cascade="all, delete-orphan")
    overrides: Mapped[list["CoverageOverride"]] = relationship(cascade="all, delete-orphan")


class Assignment(Base):
    """Resource allocation: which employee works on which process (and as PRIMARY or BACKUP)."""
    __tablename__ = "assignments"
    __table_args__ = (UniqueConstraint("employee_id", "process_id", name="uq_assignment"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"))
    process_id: Mapped[int] = mapped_column(ForeignKey("processes.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(10), default="PRIMARY")  # PRIMARY | BACKUP
    allocation_pct: Mapped[int] = mapped_column(Integer, default=100)

    employee: Mapped[Employee] = relationship(back_populates="assignments")
    process: Mapped[Process] = relationship(back_populates="assignments")


class CoverageOverride(Base):
    """Minimum staffing on specific weekdays or dates (date wins over weekday wins over default)."""
    __tablename__ = "coverage_overrides"
    id: Mapped[int] = mapped_column(primary_key=True)
    process_id: Mapped[int] = mapped_column(ForeignKey("processes.id", ondelete="CASCADE"))
    weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)
    on_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    min_staff: Mapped[int] = mapped_column(Integer, default=1)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)


class Holiday(Base):
    __tablename__ = "holidays"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date, unique=True)
    name: Mapped[str] = mapped_column(String(120))


class Leave(Base):
    __tablename__ = "leaves"
    __table_args__ = (UniqueConstraint("employee_id", "date", name="uq_leave"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"))
    date: Mapped[date] = mapped_column(Date)
    type: Mapped[str] = mapped_column(String(20), default="LEAVE")        # LEAVE | COMP_OFF | SICK
    status: Mapped[str] = mapped_column(String(20), default="APPROVED")   # APPROVED | PENDING | REJECTED
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)


class Roster(Base):
    __tablename__ = "rosters"
    __table_args__ = (UniqueConstraint("year", "month", name="uq_roster_month"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT")      # DRAFT | PUBLISHED
    solver_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    profile: Mapped[str | None] = mapped_column(String(40), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")   # increments on every publish
    entries: Mapped[list["RosterEntry"]] = relationship(cascade="all, delete-orphan")
    versions: Mapped[list["RosterVersion"]] = relationship(cascade="all, delete-orphan")


class RosterEntry(Base):
    __tablename__ = "roster_entries"
    __table_args__ = (UniqueConstraint("roster_id", "employee_id", "date", name="uq_entry"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("rosters.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10))   # WORK | OFF | HOL | LEAVE | COMP
    locked: Mapped[bool] = mapped_column(Boolean, default=False)  # manual edits are locked & survive regeneration


class RosterVersion(Base):
    """Immutable snapshot taken every time a roster is published."""
    __tablename__ = "roster_versions"
    __table_args__ = (UniqueConstraint("roster_id", "version", name="uq_roster_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("rosters.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    published_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    published_by: Mapped[str] = mapped_column(String(80), default="")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    warnings: Mapped[int] = mapped_column(Integer, default=0)
    coverage_pct: Mapped[float] = mapped_column(default=100.0)
    override: Mapped[bool] = mapped_column(Boolean, default=False)   # published with unresolved errors
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)       # {employee_id: {date: status}}


class ActivityLog(Base):
    __tablename__ = "activity_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(30))     # config | generate | edit | publish | change | notification
    message: Mapped[str] = mapped_column(Text)
    roster_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)