"""Small helpers shared by the HR views."""
from ...extensions import db
from ..models import CURRENT_STATUSES, Department, Designation, Employee, LeaveType

PER_PAGE = 15


def safe_next(default: str) -> str:
    """A `next` parameter, only if it is a same-site path."""
    from flask import request

    nxt = request.values.get("next") or ""
    return nxt if nxt.startswith("/") and not nxt.startswith("//") else default


def clean(value):
    value = (value or "").strip() if isinstance(value, str) else value
    return value or None


def employee_choices(blank: str | None = "—", current_only: bool = True, include_id: int | None = None):
    stmt = db.select(Employee).order_by(Employee.first_name, Employee.last_name)
    if current_only:
        cond = Employee.status.in_(CURRENT_STATUSES)
        if include_id:
            cond = db.or_(cond, Employee.id == include_id)
        stmt = stmt.where(cond)
    opts = [(e.id, f"{e.full_name} · {e.employee_code}") for e in db.session.scalars(stmt)]
    return ([(0, blank)] if blank else []) + opts


def department_choices(blank: str = "—"):
    rows = db.session.scalars(db.select(Department).order_by(Department.name))
    return [(0, blank)] + [(d.id, d.name) for d in rows]


def designation_choices(blank: str = "—"):
    rows = db.session.scalars(db.select(Designation).order_by(Designation.title))
    return [(0, blank)] + [(d.id, d.title) for d in rows]


def leave_type_choices(include_id: int | None = None):
    cond = LeaveType.is_active.is_(True)
    if include_id:
        cond = db.or_(cond, LeaveType.id == include_id)
    rows = db.session.scalars(db.select(LeaveType).where(cond).order_by(LeaveType.name))
    return [(t.id, f"{t.name} ({t.code})" + ("" if t.is_paid else " · unpaid")) for t in rows]


def all_departments():
    return db.session.scalars(db.select(Department).order_by(Department.name)).all()
