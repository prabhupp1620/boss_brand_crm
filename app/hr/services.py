"""HR calculations: working days, leave balances, loss of pay and payslips."""
import os
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal

from flask import current_app
from sqlalchemy import func

from ..extensions import db
from .models import (
    CURRENT_STATUSES,
    DEDUCTION_FIELDS,
    EARNING_FIELDS,
    Attendance,
    Employee,
    Holiday,
    LeaveAllocation,
    LeaveRequest,
    LeaveType,
    Payslip,
    SalaryStructure,
)

ONE = Decimal("1")
HALF = Decimal("0.5")
ZERO = Decimal("0")


# --- calendar ----------------------------------------------------------------

def weekly_off_days() -> set[int]:
    """Weekdays that are off (Mon=0 … Sun=6). HR_WEEKLY_OFF_DAYS="5,6" for Sat+Sun."""
    raw = current_app.config.get("HR_WEEKLY_OFF_DAYS") or os.getenv("HR_WEEKLY_OFF_DAYS", "6")
    return {int(x) for x in str(raw).split(",") if x.strip().isdigit() and int(x) < 7}


def daterange(start: date, end: date):
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def month_bounds(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def holiday_map(start: date, end: date, include_optional: bool = False) -> dict[date, str]:
    stmt = db.select(Holiday).where(Holiday.date.between(start, end))
    if not include_optional:
        stmt = stmt.where(Holiday.is_optional.is_(False))
    return {h.date: h.name for h in db.session.scalars(stmt)}


def working_days(start: date, end: date) -> list[date]:
    offs = weekly_off_days()
    hols = holiday_map(start, end)
    return [d for d in daterange(start, end) if d.weekday() not in offs and d not in hols]


def leave_days(start: date, end: date, half_day: bool = False) -> Decimal:
    if end < start:
        return ZERO
    n = len(working_days(start, end))
    if half_day:
        return HALF if n else ZERO
    return Decimal(n)


# --- leave -------------------------------------------------------------------

def allocated_days(employee_id: int, leave_type: LeaveType, year: int) -> Decimal:
    override = db.session.scalar(
        db.select(LeaveAllocation.days).filter_by(
            employee_id=employee_id, leave_type_id=leave_type.id, year=year
        )
    )
    return Decimal(override if override is not None else (leave_type.days_per_year or 0))


def _days_in_year(employee_id, leave_type_id, year, statuses, exclude_id=None) -> Decimal:
    # A request counts against the year it starts in; requests may not cross a year.
    stmt = db.select(func.coalesce(func.sum(LeaveRequest.days), 0)).where(
        LeaveRequest.employee_id == employee_id,
        LeaveRequest.leave_type_id == leave_type_id,
        LeaveRequest.status.in_(statuses),
        LeaveRequest.start_date.between(date(year, 1, 1), date(year, 12, 31)),
    )
    if exclude_id is not None:
        stmt = stmt.where(LeaveRequest.id != exclude_id)
    return Decimal(db.session.scalar(stmt) or 0)


def leave_balance(employee_id: int, leave_type: LeaveType, year: int, exclude_id=None) -> dict:
    allocated = allocated_days(employee_id, leave_type, year)
    used = _days_in_year(employee_id, leave_type.id, year, ("approved",), exclude_id)
    pending = _days_in_year(employee_id, leave_type.id, year, ("pending",), exclude_id)
    return {
        "type": leave_type,
        "allocated": allocated,
        "used": used,
        "pending": pending,
        "available": allocated - used - pending,
    }


def balances_for(employee_id: int, year: int) -> list[dict]:
    types = db.session.scalars(
        db.select(LeaveType).filter_by(is_active=True).order_by(LeaveType.name)
    ).all()
    return [leave_balance(employee_id, t, year) for t in types]


def find_overlap(employee_id: int, start: date, end: date, exclude_id=None):
    stmt = db.select(LeaveRequest).where(
        LeaveRequest.employee_id == employee_id,
        LeaveRequest.status.in_(("pending", "approved")),
        LeaveRequest.start_date <= end,
        LeaveRequest.end_date >= start,
    )
    if exclude_id is not None:
        stmt = stmt.where(LeaveRequest.id != exclude_id)
    return db.session.scalars(stmt).first()


def check_leave(employee: Employee, leave_type: LeaveType, start: date, end: date,
                half_day: bool, exclude_id=None) -> tuple[Decimal, str | None]:
    """Return (working days, error message or None)."""
    if end < start:
        return ZERO, "The end date is before the start date."
    if start.year != end.year:
        return ZERO, "Leave can't cross a year boundary — split it into two requests."
    if half_day and start != end:
        return ZERO, "A half day must start and end on the same date."
    if employee.date_of_joining and start < employee.date_of_joining:
        return ZERO, f"{employee.full_name} joined on {employee.date_of_joining:%d %b %Y}."
    if employee.date_of_exit and end > employee.date_of_exit:
        return ZERO, f"{employee.full_name}'s last day is {employee.date_of_exit:%d %b %Y}."

    days = leave_days(start, end, half_day)
    if days == 0:
        return ZERO, "Those dates fall entirely on weekly offs or holidays."

    clash = find_overlap(employee.id, start, end, exclude_id)
    if clash:
        return days, f"Overlaps a {clash.status} {clash.leave_type.name} request ({clash.range_label})."

    if leave_type.is_paid:
        bal = leave_balance(employee.id, leave_type, start.year, exclude_id)
        if days > bal["available"]:
            return days, (
                f"Only {fmt_days(bal['available'])} day(s) of {leave_type.name} available "
                f"for {start.year}; this request needs {fmt_days(days)}."
            )
    return days, None


def on_leave(day: date) -> list[LeaveRequest]:
    return db.session.scalars(
        db.select(LeaveRequest)
        .where(LeaveRequest.status == "approved", LeaveRequest.start_date <= day, LeaveRequest.end_date >= day)
        .order_by(LeaveRequest.start_date)
    ).all()


def fmt_days(value) -> str:
    d = Decimal(value or 0).normalize()
    return f"{d:f}"


# --- salary & payroll ----------------------------------------------------------

def current_salary(employee_id: int, on: date | None = None) -> SalaryStructure | None:
    on = on or date.today()
    return db.session.scalars(
        db.select(SalaryStructure)
        .where(SalaryStructure.employee_id == employee_id, SalaryStructure.effective_from <= on)
        .order_by(SalaryStructure.effective_from.desc(), SalaryStructure.id.desc())
    ).first()


def payroll_employees(year: int, month: int) -> list[Employee]:
    """Everyone employed for at least one day of the month."""
    start, end = month_bounds(year, month)
    return db.session.scalars(
        db.select(Employee)
        .where(
            Employee.date_of_joining <= end,
            db.or_(Employee.date_of_exit.is_(None), Employee.date_of_exit >= start),
            # An exit without a date can't be prorated, so it is left out.
            db.or_(Employee.status.in_(CURRENT_STATUSES), Employee.date_of_exit.isnot(None)),
        )
        .order_by(Employee.employee_code)
    ).all()


def unpaid_days(employee: Employee, year: int, month: int) -> Decimal:
    """Days in the month that are not paid: before joining / after exit, unpaid
    leave, and absences marked in attendance. Each day is counted once."""
    start, end = month_bounds(year, month)
    unpaid: dict[date, Decimal] = {}

    for d in daterange(start, end):
        if not employee.employed_on(d):
            unpaid[d] = ONE

    offs = weekly_off_days()
    hols = holiday_map(start, end)
    leaves = db.session.scalars(
        db.select(LeaveRequest)
        .join(LeaveType)
        .where(
            LeaveRequest.employee_id == employee.id,
            LeaveRequest.status == "approved",
            LeaveType.is_paid.is_(False),
            LeaveRequest.start_date <= end,
            LeaveRequest.end_date >= start,
        )
    ).all()
    for req in leaves:
        for d in daterange(max(req.start_date, start), min(req.end_date, end)):
            if d.weekday() in offs or d in hols:
                continue
            unpaid[d] = max(unpaid.get(d, ZERO), HALF if req.half_day else ONE)

    marks = db.session.scalars(
        db.select(Attendance).where(
            Attendance.employee_id == employee.id,
            Attendance.date.between(start, end),
            Attendance.status.in_(("absent", "half-day")),
        )
    ).all()
    for a in marks:
        unpaid[a.date] = max(unpaid.get(a.date, ZERO), ONE if a.status == "absent" else HALF)

    return sum(unpaid.values(), ZERO)


def build_payslip(employee: Employee, year: int, month: int) -> Payslip | None:
    _, end = month_bounds(year, month)
    salary = current_salary(employee.id, end)
    if salary is None:
        return None
    slip = Payslip(
        employee=employee,
        days_in_month=monthrange(year, month)[1],
        lop_days=unpaid_days(employee, year, month),
        bonus=0,
    )
    for field in EARNING_FIELDS + DEDUCTION_FIELDS:
        setattr(slip, field, getattr(salary, field))
    slip.recalculate()
    return slip


def generate_payslips(run) -> list[str]:
    """(Re)build every payslip in a draft run. Returns names skipped for having no salary."""
    run.payslips.clear()
    db.session.flush()
    skipped = []
    for emp in payroll_employees(run.year, run.month):
        slip = build_payslip(emp, run.year, run.month)
        if slip is None:
            skipped.append(emp.full_name)
        else:
            run.payslips.append(slip)
    return skipped
