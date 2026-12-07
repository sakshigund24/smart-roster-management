from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, create_model, field_validator
import re


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def optional(model):
    """Build a PATCH schema where every field of `model` is optional."""
    fields = {k: (Optional[v.annotation], None) for k, v in model.model_fields.items()}
    return create_model(model.__name__ + "Update", **fields)


_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _weekday_ok(v):
    if v is not None and not 0 <= v <= 6:
        raise ValueError("weekday must be 0 (Mon) – 6 (Sun)")
    return v


class PodIn(BaseModel):
    name: str
    lead_id: Optional[int] = None
class PodOut(PodIn, ORM):
    id: int


class EmployeeIn(BaseModel):
    name: str
    email: Optional[str] = None
    pod_id: Optional[int] = None
    is_active: bool = True
    weekly_offs: int = 1
    max_consecutive_days: int = 6
    fixed_off_weekday: Optional[int] = None
    preferred_off_weekdays: list[int] = []
    max_concurrent_brands: int = 2
    shift_start: str = "09:00"
    shift_end: str = "21:00"
    notes: Optional[str] = None

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        if not v.strip():
            raise ValueError("name is required")
        return v.strip()

    @field_validator("weekly_offs")
    @classmethod
    def _wo(cls, v):
        if not 0 <= v <= 3:
            raise ValueError("weekly_offs must be 0-3")
        return v

    @field_validator("max_consecutive_days")
    @classmethod
    def _mc(cls, v):
        if not 1 <= v <= 14:
            raise ValueError("max_consecutive_days must be 1-14")
        return v

    @field_validator("max_concurrent_brands")
    @classmethod
    def _cb(cls, v):
        if not 1 <= v <= 10:
            raise ValueError("max_concurrent_brands must be 1-10")
        return v

    @field_validator("fixed_off_weekday")
    @classmethod
    def _fo(cls, v):
        return _weekday_ok(v)

    @field_validator("preferred_off_weekdays")
    @classmethod
    def _po(cls, v):
        for x in v:
            _weekday_ok(x)
        return sorted(set(v))

    @field_validator("shift_start", "shift_end")
    @classmethod
    def _t(cls, v):
        if not _TIME.match(v):
            raise ValueError("time must be HH:MM")
        return v
class EmployeeOut(EmployeeIn, ORM):
    id: int


class BrandIn(BaseModel):
    name: str
    pod_id: Optional[int] = None
    is_active: bool = True
class BrandOut(BrandIn, ORM):
    id: int


class ProcessIn(BaseModel):
    brand_id: int
    name: str
    calendar_type: str = "DAILY_EXCEPT_HOLIDAYS"
    operating_weekdays: list[int] = []
    operates_on_holidays: bool = False
    min_coverage: int = 1
    shift_start: str = "09:00"
    shift_end: str = "18:00"
    is_active: bool = True

    @field_validator("calendar_type")
    @classmethod
    def _cal(cls, v):
        if v not in ("365", "DAILY_EXCEPT_HOLIDAYS", "SUN_HOLIDAYS_OFF", "CUSTOM"):
            raise ValueError("calendar_type must be 365, DAILY_EXCEPT_HOLIDAYS, SUN_HOLIDAYS_OFF or CUSTOM")
        return v

    @field_validator("min_coverage")
    @classmethod
    def _mc(cls, v):
        if not 0 <= v <= 50:
            raise ValueError("min_coverage must be 0-50")
        return v

    @field_validator("operating_weekdays")
    @classmethod
    def _wd(cls, v):
        for x in v:
            _weekday_ok(x)
        return sorted(set(v))

    @field_validator("shift_start", "shift_end")
    @classmethod
    def _t(cls, v):
        if not _TIME.match(v):
            raise ValueError("time must be HH:MM")
        return v
class ProcessOut(ProcessIn, ORM):
    id: int


class AssignmentIn(BaseModel):
    employee_id: int
    process_id: int
    role: str = "PRIMARY"
    allocation_pct: int = 100

    @field_validator("role")
    @classmethod
    def _r(cls, v):
        if v not in ("PRIMARY", "BACKUP"):
            raise ValueError("role must be PRIMARY or BACKUP")
        return v

    @field_validator("allocation_pct")
    @classmethod
    def _a(cls, v):
        if not 0 <= v <= 100:
            raise ValueError("allocation_pct must be 0-100")
        return v
class AssignmentOut(AssignmentIn, ORM):
    id: int


class OverrideIn(BaseModel):
    process_id: int
    weekday: Optional[int] = None
    on_date: Optional[date] = None
    min_staff: int = 1
    note: Optional[str] = None

    @field_validator("weekday")
    @classmethod
    def _w(cls, v):
        return _weekday_ok(v)

    @field_validator("min_staff")
    @classmethod
    def _m(cls, v):
        if not 0 <= v <= 50:
            raise ValueError("min_staff must be 0-50")
        return v
class OverrideOut(OverrideIn, ORM):
    id: int


class HolidayIn(BaseModel):
    date: date
    name: str
class HolidayOut(HolidayIn, ORM):
    id: int


class LeaveIn(BaseModel):
    employee_id: int
    date: date
    type: str = "LEAVE"
    status: str = "APPROVED"
    reason: Optional[str] = None

    @field_validator("type")
    @classmethod
    def _ty(cls, v):
        if v not in ("LEAVE", "COMP_OFF", "SICK"):
            raise ValueError("type must be LEAVE, COMP_OFF or SICK")
        return v

    @field_validator("status")
    @classmethod
    def _st(cls, v):
        if v not in ("APPROVED", "PENDING", "REJECTED"):
            raise ValueError("status must be APPROVED, PENDING or REJECTED")
        return v
class LeaveOut(LeaveIn, ORM):
    id: int


class GenerateIn(BaseModel):
    year: int
    month: int
    profile: str = "balanced"
    keep_locks: bool = True          # False = explicit "unlock all manual edits" regeneration
    vary: bool = False               # True = pick a different (equally good) solution each time
    time_limit: Optional[float] = None


class CellEdit(BaseModel):
    employee_id: int
    date: date
    status: str
    lock: bool = True


class EditIn(BaseModel):
    edits: list[CellEdit]
    dry_run: bool = False
    add_assignment: Optional[AssignmentIn] = None
    guard: bool = False              # refuse the change if it creates a new mandatory conflict
    source: str = "manual"           # manual | resolution
    note: Optional[str] = None


class ImpactIn(BaseModel):
    employee_id: int
    dates: list[date]
    type: str = "LEAVE"
    try_auto: bool = True


class PlanChange(BaseModel):
    employee_id: int
    date: date
    status: str


class ApplyChangeIn(ImpactIn):
    mode: str = "record_only"        # record_only | auto_resolve | apply_plan
    reason: Optional[str] = None
    changes: list[PlanChange] = []
    add_assignments: list[AssignmentIn] = []
    force: bool = False


class PublishIn(BaseModel):
    force: bool = False
    note: Optional[str] = None


class CompareIn(BaseModel):
    year: int
    month: int
    profiles: list[str] = ["balanced", "preference_first", "fairness_first"]


class AdoptIn(BaseModel):
    year: int
    month: int
    label: str
    grid: dict


class BulkBrandAssignIn(BaseModel):
    employee_id: int
    brand_id: int
    role: str = "PRIMARY"
    allocation_pct: int = 100