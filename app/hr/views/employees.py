from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ...extensions import db
from ...models import User
from .. import can_payroll, guard
from ..forms import EmployeeForm
from ..models import (
    EMPLOYEE_STATUSES,
    EMPLOYMENT_TYPES,
    Attendance,
    Employee,
    LeaveRequest,
    Payslip,
    PayrollRun,
    SalaryStructure,
)
from ..services import balances_for, current_salary, month_bounds
from . import PER_PAGE, all_departments, clean, department_choices, designation_choices, employee_choices

employees_bp = Blueprint("hr_employees", __name__, url_prefix="/hr/employees")
guard(employees_bp)

FORM_SECTIONS = (
    ("Personal details", "Who they are and how to reach them",
     ("first_name", "last_name", "gender", "date_of_birth", "email", "phone",
      "emergency_contact_name", "emergency_contact_phone", "address")),
    ("Job", "Role, reporting line and employment dates",
     ("employee_code", "department_id", "designation_id", "manager_id", "employment_type", "status",
      "date_of_joining", "date_of_exit", "work_location", "user_id")),
    ("Bank & statutory", "Used for salary transfers and payslips",
     ("bank_name", "bank_account_no", "bank_ifsc", "pan", "uan")),
    ("Notes", "Internal only", ("notes",)),
)
FORM_HINTS = {
    "user_id": "Link a CRM login if this person also uses the admin panel.",
    "date_of_exit": "Required when the status is Exited.",
    "manager_id": "Their line manager.",
}
FULL_WIDTH = ("address", "notes")


def _populate(form, emp=None):
    form.department_id.choices = department_choices()
    form.designation_id.choices = designation_choices()
    form.manager_id.choices = [
        c for c in employee_choices("No manager", include_id=emp.manager_id if emp else None)
        if not emp or c[0] != emp.id
    ]
    taken = db.select(Employee.user_id).where(Employee.user_id.isnot(None))
    if emp and emp.user_id:
        taken = taken.where(Employee.user_id != emp.user_id)
    users = db.session.scalars(
        db.select(User).where(User.role != "customer", User.id.not_in(taken)).order_by(User.name)
    )
    form.user_id.choices = [(0, "No CRM login")] + [(u.id, f"{u.name} · {u.email}") for u in users]


def _unique_errors(form, exclude_id=None):
    bad = False
    for col, field in ((Employee.employee_code, form.employee_code), (Employee.email, form.email)):
        value = clean(field.data)
        if not value:
            continue
        value = value.upper() if field is form.employee_code else value.lower()
        stmt = db.select(Employee.id).where(col == value)
        if exclude_id:
            stmt = stmt.where(Employee.id != exclude_id)
        if db.session.scalar(stmt):
            field.errors.append("Already used by another employee.")
            bad = True
    return bad


def _apply(emp, form):
    for name in ("first_name", "last_name", "phone", "address", "emergency_contact_name",
                 "emergency_contact_phone", "work_location", "bank_name", "bank_account_no", "notes"):
        setattr(emp, name, clean(getattr(form, name).data))
    emp.first_name = form.first_name.data.strip()
    emp.employee_code = (clean(form.employee_code.data) or "").upper() or emp.employee_code
    emp.email = (clean(form.email.data) or "").lower() or None
    emp.gender = form.gender.data or None
    emp.date_of_birth = form.date_of_birth.data
    emp.department_id = form.department_id.data or None
    emp.designation_id = form.designation_id.data or None
    emp.manager_id = form.manager_id.data or None
    emp.user_id = form.user_id.data or None
    emp.employment_type = form.employment_type.data
    emp.status = form.status.data
    emp.date_of_joining = form.date_of_joining.data
    emp.date_of_exit = form.date_of_exit.data
    emp.bank_ifsc = (clean(form.bank_ifsc.data) or "").upper() or None
    emp.pan = (clean(form.pan.data) or "").upper() or None
    emp.uan = clean(form.uan.data)


def _render_form(form, emp):
    return render_template(
        "hr/form.html", form=form, sections=FORM_SECTIONS, hints=FORM_HINTS, full=FULL_WIDTH,
        title="Edit employee" if emp else "New employee",
        subtitle=f"{emp.full_name} · {emp.employee_code}" if emp else "Add someone to the team",
        back=("Employees", url_for("hr_employees.index")), width=900,
        cancel=url_for("hr_employees.view", emp_id=emp.id) if emp else url_for("hr_employees.index"),
    )


@employees_bp.route("/")
def index():
    q = (request.args.get("q") or "").strip()
    department = request.args.get("department", 0, type=int)
    status = (request.args.get("status") or "current").strip()
    emp_type = (request.args.get("type") or "").strip()
    page = request.args.get("page", 1, type=int)

    stmt = db.select(Employee)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(db.or_(
            Employee.first_name.ilike(like), Employee.last_name.ilike(like),
            db.func.concat(Employee.first_name, " ", Employee.last_name).ilike(like),
            Employee.employee_code.ilike(like), Employee.email.ilike(like), Employee.phone.ilike(like),
        ))
    if department:
        stmt = stmt.where(Employee.department_id == department)
    if status == "current":
        stmt = stmt.where(Employee.status != "exited")
    elif status in EMPLOYEE_STATUSES:
        stmt = stmt.where(Employee.status == status)
    if emp_type in EMPLOYMENT_TYPES:
        stmt = stmt.where(Employee.employment_type == emp_type)

    pagination = db.paginate(stmt.order_by(Employee.first_name, Employee.last_name),
                             page=page, per_page=PER_PAGE, error_out=False)
    return render_template(
        "hr/employees/index.html", pagination=pagination, employees=pagination.items,
        departments=all_departments(), statuses=EMPLOYEE_STATUSES, types=EMPLOYMENT_TYPES,
        q=q, department=department, status=status, emp_type=emp_type,
    )


@employees_bp.route("/new", methods=["GET", "POST"])
def create():
    form = EmployeeForm()
    _populate(form)
    if request.method == "GET":
        form.date_of_joining.data = date.today()
    if form.validate_on_submit() and not _unique_errors(form):
        emp = Employee()
        _apply(emp, form)
        db.session.add(emp)
        db.session.flush()
        if not emp.employee_code:
            emp.employee_code = f"EMP{emp.id:04d}"
        db.session.commit()
        flash(f"Employee “{emp.full_name}” added as {emp.employee_code}.", "success")
        if can_payroll():
            flash("Next: set their salary so they're included in payroll.", "warning")
        return redirect(url_for("hr_employees.view", emp_id=emp.id))
    return _render_form(form, None)


@employees_bp.route("/<int:emp_id>")
def view(emp_id):
    emp = db.session.get(Employee, emp_id) or abort(404)
    today = date.today()
    year = request.args.get("year", today.year, type=int)

    leaves = db.session.scalars(
        db.select(LeaveRequest).filter_by(employee_id=emp.id).order_by(LeaveRequest.start_date.desc()).limit(8)
    ).all()
    start, end = month_bounds(today.year, today.month)
    month_marks = dict(db.session.execute(
        db.select(Attendance.status, db.func.count(Attendance.id))
        .where(Attendance.employee_id == emp.id, Attendance.date.between(start, end))
        .group_by(Attendance.status)
    ).all())
    reports = db.session.scalars(
        db.select(Employee).where(Employee.manager_id == emp.id, Employee.status != "exited").order_by(Employee.first_name)
    ).all()

    ctx = {}
    if can_payroll():
        ctx["salary"] = current_salary(emp.id)
        ctx["salary_history"] = db.session.scalars(
            db.select(SalaryStructure).filter_by(employee_id=emp.id)
            .order_by(SalaryStructure.effective_from.desc(), SalaryStructure.id.desc())
        ).all()
        ctx["payslips"] = db.session.scalars(
            db.select(Payslip).join(PayrollRun).where(Payslip.employee_id == emp.id)
            .order_by(PayrollRun.year.desc(), PayrollRun.month.desc()).limit(12)
        ).all()

    return render_template(
        "hr/employees/view.html", emp=emp, year=year, balances=balances_for(emp.id, year),
        leaves=leaves, month_marks=month_marks, reports=reports, today=today, **ctx,
    )


@employees_bp.route("/<int:emp_id>/edit", methods=["GET", "POST"])
def edit(emp_id):
    emp = db.session.get(Employee, emp_id) or abort(404)
    form = EmployeeForm(obj=emp)
    _populate(form, emp)
    if request.method == "GET":
        for name in ("department_id", "designation_id", "manager_id", "user_id"):
            getattr(form, name).data = getattr(emp, name) or 0
        form.gender.data = emp.gender or ""
    if form.validate_on_submit() and not _unique_errors(form, emp.id):
        _apply(emp, form)
        db.session.commit()
        flash(f"Employee “{emp.full_name}” updated.", "success")
        return redirect(url_for("hr_employees.view", emp_id=emp.id))
    return _render_form(form, emp)


@employees_bp.route("/<int:emp_id>/delete", methods=["POST"])
def delete(emp_id):
    emp = db.session.get(Employee, emp_id) or abort(404)
    if db.session.scalar(db.select(Payslip.id).filter_by(employee_id=emp.id).limit(1)):
        flash(f"{emp.full_name} has payroll history, so the record must be kept. "
              "Set their status to Exited instead.", "error")
        return redirect(url_for("hr_employees.view", emp_id=emp.id))
    name = emp.full_name
    # Leave, attendance and salary rows go with the employee (ON DELETE CASCADE);
    # people who reported to them or departments they headed are unlinked.
    db.session.delete(emp)
    db.session.commit()
    flash(f"Employee “{name}” deleted.", "success")
    return redirect(url_for("hr_employees.index"))
