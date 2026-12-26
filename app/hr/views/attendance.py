from datetime import date, datetime, timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ...extensions import db
from .. import guard
from ..models import ATTENDANCE_STATUSES, Attendance, Employee, LeaveRequest, label
from ..services import daterange, holiday_map, month_bounds, on_leave, weekly_off_days
from . import all_departments

attendance_bp = Blueprint("hr_attendance", __name__, url_prefix="/hr/attendance")
guard(attendance_bp)

CODES = {"present": "P", "wfh": "W", "half-day": "H", "absent": "A", "on-leave": "L",
         "holiday": "HO", "weekly-off": "WO"}
TONES = {"present": "success", "wfh": "info", "half-day": "warning", "absent": "danger",
         "on-leave": "info", "holiday": "neutral", "weekly-off": "neutral"}


def _parse_day(raw):
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return date.today()


def _parse_time(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw[:5], "%H:%M").time()
    except ValueError:
        return None


def _employees_on(day, department=0):
    stmt = db.select(Employee).where(
        Employee.date_of_joining <= day,
        db.or_(Employee.date_of_exit.is_(None), Employee.date_of_exit >= day),
        db.or_(Employee.status != "exited", Employee.date_of_exit.isnot(None)),
    )
    if department:
        stmt = stmt.where(Employee.department_id == department)
    return db.session.scalars(stmt.order_by(Employee.first_name, Employee.last_name)).all()


@attendance_bp.route("/", methods=["GET", "POST"])
def register():
    day = _parse_day(request.values.get("date"))
    department = request.values.get("department", 0, type=int)
    employees = _employees_on(day, department)

    if request.method == "POST":
        existing = {a.employee_id: a for a in db.session.scalars(
            db.select(Attendance).where(Attendance.date == day, Attendance.employee_id.in_([e.id for e in employees]))
        )}
        saved = cleared = 0
        for emp in employees:
            status = request.form.get(f"status_{emp.id}", "")
            row = existing.get(emp.id)
            if status not in ATTENDANCE_STATUSES:
                if row:
                    db.session.delete(row)
                    cleared += 1
                continue
            if row is None:
                row = Attendance(employee_id=emp.id, date=day)
                db.session.add(row)
            row.status = status
            row.check_in = _parse_time(request.form.get(f"in_{emp.id}"))
            row.check_out = _parse_time(request.form.get(f"out_{emp.id}"))
            row.note = (request.form.get(f"note_{emp.id}") or "").strip()[:255] or None
            saved += 1
        db.session.commit()
        msg = f"Attendance for {day:%d %b %Y} saved — {saved} marked"
        flash(msg + (f", {cleared} cleared." if cleared else "."), "success")
        return redirect(url_for("hr_attendance.register", date=day.isoformat(), department=department or None))

    marks = {a.employee_id: a for a in db.session.scalars(db.select(Attendance).where(Attendance.date == day))}
    leave_by_emp = {lr.employee_id: lr for lr in on_leave(day)}
    holiday = holiday_map(day, day).get(day)
    weekly_off = day.weekday() in weekly_off_days()

    rows = []
    for emp in employees:
        mark = marks.get(emp.id)
        leave = leave_by_emp.get(emp.id)
        if mark:
            suggested = mark.status
        elif leave and not leave.half_day:
            suggested = "on-leave"
        elif leave:
            suggested = "half-day"
        elif holiday:
            suggested = "holiday"
        elif weekly_off:
            suggested = "weekly-off"
        else:
            suggested = ""
        rows.append({"emp": emp, "mark": mark, "leave": leave, "status": suggested})

    summary = {s: sum(1 for r in rows if r["mark"] and r["mark"].status == s) for s in ATTENDANCE_STATUSES}
    return render_template(
        "hr/attendance/register.html", day=day, rows=rows, statuses=ATTENDANCE_STATUSES, label=label,
        departments=all_departments(), department=department, holiday=holiday, weekly_off=weekly_off,
        marked=len(marks), summary=summary, prev_day=day - timedelta(days=1), next_day=day + timedelta(days=1),
        today=date.today(),
    )


@attendance_bp.route("/report")
def report():
    raw = request.args.get("month") or date.today().strftime("%Y-%m")
    try:
        year, month = (int(x) for x in raw.split("-"))
        start, end = month_bounds(year, month)
    except ValueError:
        start, end = month_bounds(date.today().year, date.today().month)
    department = request.args.get("department", 0, type=int)

    stmt = db.select(Employee).where(
        Employee.date_of_joining <= end,
        db.or_(Employee.date_of_exit.is_(None), Employee.date_of_exit >= start),
    )
    if department:
        stmt = stmt.where(Employee.department_id == department)
    employees = db.session.scalars(stmt.order_by(Employee.first_name, Employee.last_name)).all()

    marks = {}
    for a in db.session.scalars(db.select(Attendance).where(Attendance.date.between(start, end))):
        marks[(a.employee_id, a.date)] = a.status

    days = list(daterange(start, end))
    offs = weekly_off_days()
    hols = holiday_map(start, end)
    today = date.today()
    # Approved leave fills days nobody marked, so the grid matches what payroll sees.
    from_leave = {}
    for lr in db.session.scalars(db.select(LeaveRequest).where(
        LeaveRequest.status == "approved", LeaveRequest.start_date <= end, LeaveRequest.end_date >= start,
    )):
        for d in daterange(max(lr.start_date, start), min(lr.end_date, end)):
            if d.weekday() not in offs and d not in hols:
                from_leave[(lr.employee_id, d)] = "half-day" if lr.half_day else "on-leave"

    rows = []
    for emp in employees:
        cells, totals = [], {s: 0 for s in ATTENDANCE_STATUSES}
        unmarked = 0
        for d in days:
            status = marks.get((emp.id, d))
            derived = status is None and (emp.id, d) in from_leave
            if derived:
                status = from_leave[(emp.id, d)]
            if status:
                totals[status] += 1
            elif emp.employed_on(d) and d <= today and d.weekday() not in offs and d not in hols:
                unmarked += 1
            cells.append((status, derived))
        rows.append({"emp": emp, "cells": cells, "totals": totals, "unmarked": unmarked})

    return render_template(
        "hr/attendance/report.html", rows=rows, days=days, offs=offs, hols=hols, codes=CODES, tones=TONES,
        month=start.strftime("%Y-%m"), month_label=start.strftime("%B %Y"),
        departments=all_departments(), department=department, label=label,
    )
