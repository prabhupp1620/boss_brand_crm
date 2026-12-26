from datetime import date, timedelta

from flask import Blueprint, render_template

from ...extensions import db
from .. import can_payroll, guard
from ..models import CURRENT_STATUSES, Attendance, Employee, Holiday, LeaveRequest, PayrollRun
from ..services import on_leave

overview_bp = Blueprint("hr", __name__, url_prefix="/hr")
guard(overview_bp)


def _next_birthday(dob: date, today: date) -> date:
    try:
        nxt = dob.replace(year=today.year)
    except ValueError:  # 29 Feb
        nxt = date(today.year, 3, 1)
    if nxt < today:
        try:
            nxt = dob.replace(year=today.year + 1)
        except ValueError:
            nxt = date(today.year + 1, 3, 1)
    return nxt


@overview_bp.route("/")
def index():
    today = date.today()
    current = db.session.scalars(db.select(Employee).where(Employee.status.in_(CURRENT_STATUSES))).all()

    by_status = {s: sum(1 for e in current if e.status == s) for s in CURRENT_STATUSES}
    out_today = on_leave(today)
    pending = db.session.scalars(
        db.select(LeaveRequest).filter_by(status="pending").order_by(LeaveRequest.start_date).limit(8)
    ).all()
    pending_total = db.session.scalar(db.select(db.func.count(LeaveRequest.id)).filter_by(status="pending"))
    marked_today = db.session.scalar(db.select(db.func.count(Attendance.id)).where(Attendance.date == today))
    holidays = db.session.scalars(
        db.select(Holiday).where(Holiday.date >= today).order_by(Holiday.date).limit(5)
    ).all()
    joiners = sorted((e for e in current if e.date_of_joining >= today - timedelta(days=30)),
                     key=lambda e: e.date_of_joining, reverse=True)[:5]
    birthdays = sorted(
        ((e, _next_birthday(e.date_of_birth, today)) for e in current if e.date_of_birth),
        key=lambda pair: pair[1],
    )
    birthdays = [(e, d) for e, d in birthdays if (d - today).days <= 30][:5]

    dept_counts = {}
    for e in current:
        name = e.department.name if e.department else "Unassigned"
        dept_counts[name] = dept_counts.get(name, 0) + 1
    top = max(dept_counts.values(), default=0)
    by_department = [
        {"label": k, "count": v, "pct": round(v * 100 / top) if top else 0}
        for k, v in sorted(dept_counts.items(), key=lambda kv: -kv[1])
    ]

    last_run = None
    if can_payroll():
        last_run = db.session.scalars(
            db.select(PayrollRun).order_by(PayrollRun.year.desc(), PayrollRun.month.desc())
        ).first()

    return render_template(
        "hr/overview.html", today=today, headcount=len(current), by_status=by_status,
        out_today=out_today, pending=pending, pending_total=pending_total, marked_today=marked_today,
        holidays=holidays, joiners=joiners, birthdays=birthdays, by_department=by_department,
        last_run=last_run,
    )
