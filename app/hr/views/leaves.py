from datetime import date, datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...extensions import db
from .. import guard
from ..forms import AllocationForm, LeaveRequestForm
from ..models import LEAVE_STATUSES, Employee, LeaveAllocation, LeaveRequest, LeaveType
from ..services import allocated_days, check_leave, fmt_days, leave_balance
from . import PER_PAGE, all_departments, clean, employee_choices, leave_type_choices, safe_next

leaves_bp = Blueprint("hr_leaves", __name__, url_prefix="/hr/leaves")
guard(leaves_bp)


def _back():
    nxt = safe_next("")
    return redirect(nxt) if nxt else None


def _render_form(form, leave=None):
    return render_template(
        "hr/leaves/form.html", form=form, leave=leave,
        title="Edit leave request" if leave else "New leave request",
        subtitle=f"{leave.employee.full_name} · {leave.leave_type.name}" if leave else "Record leave on an employee's behalf",
        back=("Leave requests", url_for("hr_leaves.index")),
        full=("reason",),
        hints={
            "start_date": "Weekly offs and holidays inside the range are not counted.",
            "half_day": "Counts as 0.5 day. From and To must be the same date.",
            "approve_now": "Skip the approval step — use when the leave is already agreed.",
        },
    )


def _validated(form, exclude_id=None):
    emp = db.session.get(Employee, form.employee_id.data)
    lt = db.session.get(LeaveType, form.leave_type_id.data)
    if not emp or not lt:
        flash("Choose an employee and a leave type.", "error")
        return None
    days, error = check_leave(emp, lt, form.start_date.data, form.end_date.data, form.half_day.data, exclude_id)
    if error:
        form.end_date.errors.append(error)
        return None
    return days


@leaves_bp.route("/")
def index():
    q = (request.args.get("q") or "").strip()
    status = (request.args.get("status") or "").strip()
    type_id = request.args.get("type", 0, type=int)
    month = (request.args.get("month") or "").strip()
    page = request.args.get("page", 1, type=int)

    stmt = db.select(LeaveRequest).join(Employee)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(db.or_(
            Employee.first_name.ilike(like), Employee.last_name.ilike(like), Employee.employee_code.ilike(like),
        ))
    if status in LEAVE_STATUSES:
        stmt = stmt.where(LeaveRequest.status == status)
    if type_id:
        stmt = stmt.where(LeaveRequest.leave_type_id == type_id)
    if len(month) == 7:
        try:
            y, m = (int(x) for x in month.split("-"))
            first = date(y, m, 1)
            last = date(y + (m == 12), m % 12 + 1, 1)
            stmt = stmt.where(LeaveRequest.start_date < last, LeaveRequest.end_date >= first)
        except ValueError:
            month = ""

    order = db.case((LeaveRequest.status == "pending", 0), else_=1)
    pagination = db.paginate(stmt.order_by(order, LeaveRequest.start_date.desc()),
                             page=page, per_page=PER_PAGE, error_out=False)
    counts = dict(db.session.execute(
        db.select(LeaveRequest.status, db.func.count(LeaveRequest.id)).group_by(LeaveRequest.status)
    ).all())
    types = db.session.scalars(db.select(LeaveType).order_by(LeaveType.name)).all()
    return render_template(
        "hr/leaves/index.html", pagination=pagination, leaves=pagination.items, counts=counts,
        types=types, statuses=LEAVE_STATUSES, q=q, status=status, type_id=type_id, month=month,
    )


@leaves_bp.route("/new", methods=["GET", "POST"])
def create():
    form = LeaveRequestForm()
    form.employee_id.choices = employee_choices("Choose employee…")
    form.leave_type_id.choices = leave_type_choices()
    if request.method == "GET":
        form.employee_id.data = request.args.get("employee", 0, type=int)
        form.start_date.data = form.end_date.data = date.today()

    if form.validate_on_submit():
        days = _validated(form)
        if days is not None:
            leave = LeaveRequest(
                employee_id=form.employee_id.data, leave_type_id=form.leave_type_id.data,
                start_date=form.start_date.data, end_date=form.end_date.data,
                half_day=form.half_day.data, days=days, reason=clean(form.reason.data),
                created_by_id=current_user.id,
            )
            if form.approve_now.data:
                leave.status = "approved"
                leave.decided_by_id = current_user.id
                leave.decided_at = datetime.utcnow()
            db.session.add(leave)
            db.session.commit()
            flash(f"Leave of {fmt_days(days)} day(s) {'approved' if form.approve_now.data else 'requested'} "
                  f"for {leave.employee.full_name}.", "success")
            return redirect(url_for("hr_leaves.view", leave_id=leave.id))
    return _render_form(form)


@leaves_bp.route("/<int:leave_id>")
def view(leave_id):
    leave = db.session.get(LeaveRequest, leave_id) or abort(404)
    balance = leave_balance(leave.employee_id, leave.leave_type, leave.start_date.year)
    return render_template("hr/leaves/view.html", leave=leave, balance=balance)


@leaves_bp.route("/<int:leave_id>/edit", methods=["GET", "POST"])
def edit(leave_id):
    leave = db.session.get(LeaveRequest, leave_id) or abort(404)
    if leave.status != "pending":
        flash("Only pending requests can be edited.", "error")
        return redirect(url_for("hr_leaves.view", leave_id=leave.id))
    form = LeaveRequestForm(obj=leave)
    form.employee_id.choices = employee_choices(None, include_id=leave.employee_id)
    form.leave_type_id.choices = leave_type_choices(include_id=leave.leave_type_id)
    if form.validate_on_submit():
        days = _validated(form, exclude_id=leave.id)
        if days is not None:
            for name in ("employee_id", "leave_type_id", "start_date", "end_date", "half_day"):
                setattr(leave, name, getattr(form, name).data)
            leave.days = days
            leave.reason = clean(form.reason.data)
            if form.approve_now.data:
                leave.status = "approved"
                leave.decided_by_id = current_user.id
                leave.decided_at = datetime.utcnow()
            db.session.commit()
            flash("Leave request updated.", "success")
            return redirect(url_for("hr_leaves.view", leave_id=leave.id))
    return _render_form(form, leave)


def _decide(leave_id, new_status, allowed_from):
    leave = db.session.get(LeaveRequest, leave_id) or abort(404)
    if leave.status not in allowed_from:
        flash(f"A {leave.status} request can't be {new_status}.", "error")
        return _back() or redirect(url_for("hr_leaves.view", leave_id=leave.id))
    if new_status == "approved":
        # Re-check: balance or overlaps may have changed since it was requested.
        _, error = check_leave(leave.employee, leave.leave_type, leave.start_date, leave.end_date,
                               leave.half_day, exclude_id=leave.id)
        if error:
            flash(f"Can't approve: {error}", "error")
            return _back() or redirect(url_for("hr_leaves.view", leave_id=leave.id))
    leave.status = new_status
    leave.decision_note = clean(request.form.get("note"))
    leave.decided_by_id = current_user.id
    leave.decided_at = datetime.utcnow()
    db.session.commit()
    flash(f"{leave.employee.full_name}'s {leave.leave_type.name} ({leave.range_label}) {new_status}.", "success")
    return _back() or redirect(url_for("hr_leaves.view", leave_id=leave.id))


@leaves_bp.route("/<int:leave_id>/approve", methods=["POST"])
def approve(leave_id):
    return _decide(leave_id, "approved", ("pending",))


@leaves_bp.route("/<int:leave_id>/reject", methods=["POST"])
def reject(leave_id):
    return _decide(leave_id, "rejected", ("pending",))


@leaves_bp.route("/<int:leave_id>/cancel", methods=["POST"])
def cancel(leave_id):
    return _decide(leave_id, "cancelled", ("pending", "approved"))


@leaves_bp.route("/<int:leave_id>/delete", methods=["POST"])
def delete(leave_id):
    leave = db.session.get(LeaveRequest, leave_id) or abort(404)
    db.session.delete(leave)
    db.session.commit()
    flash("Leave request deleted.", "success")
    return redirect(url_for("hr_leaves.index"))


# --- balances ----------------------------------------------------------------

@leaves_bp.route("/balances")
def balances():
    year = request.args.get("year", date.today().year, type=int)
    department = request.args.get("department", 0, type=int)
    q = (request.args.get("q") or "").strip()

    stmt = db.select(Employee).where(Employee.status != "exited")
    if department:
        stmt = stmt.where(Employee.department_id == department)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(db.or_(Employee.first_name.ilike(like), Employee.last_name.ilike(like),
                                 Employee.employee_code.ilike(like)))
    employees = db.session.scalars(stmt.order_by(Employee.first_name, Employee.last_name)).all()
    types = db.session.scalars(
        db.select(LeaveType).where(LeaveType.is_active.is_(True), LeaveType.is_paid.is_(True)).order_by(LeaveType.name)
    ).all()
    overrides = {
        (a.employee_id, a.leave_type_id) for a in db.session.scalars(db.select(LeaveAllocation).filter_by(year=year))
    }
    rows = [(e, [leave_balance(e.id, t, year) for t in types]) for e in employees]
    return render_template(
        "hr/leaves/balances.html", rows=rows, types=types, year=year, overrides=overrides,
        departments=all_departments(), department=department, q=q,
        years=range(date.today().year - 2, date.today().year + 2),
    )


@leaves_bp.route("/balances/<int:emp_id>/<int:type_id>/<int:year>", methods=["GET", "POST"])
def allocation(emp_id, type_id, year):
    emp = db.session.get(Employee, emp_id) or abort(404)
    lt = db.session.get(LeaveType, type_id) or abort(404)
    alloc = db.session.scalar(db.select(LeaveAllocation).filter_by(employee_id=emp.id, leave_type_id=lt.id, year=year))
    form = AllocationForm(obj=alloc)
    if request.method == "GET" and alloc is None:
        form.days.data = allocated_days(emp.id, lt, year)

    if form.validate_on_submit():
        if alloc is None:
            alloc = LeaveAllocation(employee_id=emp.id, leave_type_id=lt.id, year=year)
            db.session.add(alloc)
        alloc.days = form.days.data
        alloc.note = clean(form.note.data)
        db.session.commit()
        flash(f"{emp.full_name}: {lt.name} for {year} set to {fmt_days(alloc.days)} day(s).", "success")
        return redirect(url_for("hr_leaves.balances", year=year))

    bal = leave_balance(emp.id, lt, year)
    return render_template(
        "hr/form.html", form=form, title=f"{lt.name} · {year}",
        subtitle=f"{emp.full_name} — default {fmt_days(lt.days_per_year)}, used {fmt_days(bal['used'])}, "
                 f"pending {fmt_days(bal['pending'])}",
        back=("Leave balances", url_for("hr_leaves.balances", year=year)),
        hints={"days": "Total days for the year, including anything carried forward."},
        extra_action=(url_for("hr_leaves.reset_allocation", emp_id=emp.id, type_id=lt.id, year=year), "Reset to default")
        if alloc else None,
    )


@leaves_bp.route("/balances/<int:emp_id>/<int:type_id>/<int:year>/reset", methods=["POST"])
def reset_allocation(emp_id, type_id, year):
    alloc = db.session.scalar(db.select(LeaveAllocation).filter_by(employee_id=emp_id, leave_type_id=type_id, year=year))
    if alloc:
        db.session.delete(alloc)
        db.session.commit()
        flash("Allocation reset to the leave type's default.", "success")
    return redirect(url_for("hr_leaves.balances", year=year))
