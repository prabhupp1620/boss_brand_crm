from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ...extensions import db
from .. import PAYROLL_ROLES, guard
from ..forms import SalaryForm
from ..models import DEDUCTION_FIELDS, EARNING_FIELDS, Employee, SalaryStructure
from ..services import current_salary
from . import PER_PAGE, all_departments, clean, employee_choices, safe_next

salaries_bp = Blueprint("hr_salaries", __name__, url_prefix="/hr/salaries")
guard(salaries_bp, PAYROLL_ROLES)

SECTIONS = (
    ("Employee", "Whose pay this is and when it starts", ("employee_id", "effective_from", "note")),
    ("Earnings", "Monthly amounts, before deductions", EARNING_FIELDS),
    ("Deductions", "Monthly amounts withheld from pay", DEDUCTION_FIELDS),
)
HINTS = {
    "effective_from": "A raise is a new salary row with a later date — history is kept.",
    "pf": "Commonly 12% of basic.",
    "professional_tax": "Set per your state's slab.",
}


def _render(form, salary=None):
    return render_template(
        "hr/salaries/form.html", form=form, salary=salary, sections=SECTIONS, hints=HINTS,
        title="Edit salary" if salary else "Set salary",
        subtitle=f"{salary.employee.full_name} · from {salary.effective_from:%d %b %Y}" if salary
        else "Monthly salary structure",
        back=("Salary structures", url_for("hr_salaries.index")),
        cancel=safe_next(url_for("hr_salaries.index")),
    )


def _apply(s, form):
    s.employee_id = form.employee_id.data
    s.effective_from = form.effective_from.data
    for f in EARNING_FIELDS + DEDUCTION_FIELDS:
        setattr(s, f, getattr(form, f).data or 0)
    s.note = clean(form.note.data)


def _duplicate(form, exclude_id=None):
    stmt = db.select(SalaryStructure.id).filter_by(
        employee_id=form.employee_id.data, effective_from=form.effective_from.data)
    if exclude_id:
        stmt = stmt.where(SalaryStructure.id != exclude_id)
    if db.session.scalar(stmt):
        form.effective_from.errors.append("This employee already has a salary starting on that date — edit it instead.")
        return True
    return False


@salaries_bp.route("/")
def index():
    q = (request.args.get("q") or "").strip()
    department = request.args.get("department", 0, type=int)
    missing = request.args.get("missing") == "1"
    page = request.args.get("page", 1, type=int)

    stmt = db.select(Employee).where(Employee.status != "exited")
    if q:
        like = f"%{q}%"
        stmt = stmt.where(db.or_(Employee.first_name.ilike(like), Employee.last_name.ilike(like),
                                 Employee.employee_code.ilike(like)))
    if department:
        stmt = stmt.where(Employee.department_id == department)
    if missing:
        stmt = stmt.where(~db.exists().where(SalaryStructure.employee_id == Employee.id))
    pagination = db.paginate(stmt.order_by(Employee.first_name, Employee.last_name),
                             page=page, per_page=PER_PAGE, error_out=False)
    rows = [(e, current_salary(e.id)) for e in pagination.items]
    totals = [s for _, s in rows if s]
    return render_template(
        "hr/salaries/index.html", rows=rows, pagination=pagination, departments=all_departments(),
        q=q, department=department, missing=missing,
        page_gross=sum((s.gross for s in totals), 0), page_net=sum((s.net for s in totals), 0),
    )


@salaries_bp.route("/new", methods=["GET", "POST"])
def create():
    form = SalaryForm()
    form.employee_id.choices = employee_choices("Choose employee…")
    if request.method == "GET":
        emp_id = request.args.get("employee", 0, type=int)
        form.employee_id.data = emp_id
        form.effective_from.data = date.today().replace(day=1)
        prev = current_salary(emp_id) if emp_id else None
        if prev:  # start a revision from the current figures
            for f in EARNING_FIELDS + DEDUCTION_FIELDS:
                getattr(form, f).data = getattr(prev, f)
    if form.validate_on_submit() and not _duplicate(form):
        s = SalaryStructure()
        _apply(s, form)
        db.session.add(s)
        db.session.commit()
        flash(f"Salary saved for {s.employee.full_name} from {s.effective_from:%d %b %Y}.", "success")
        return redirect(safe_next(url_for("hr_salaries.index")))
    return _render(form)


@salaries_bp.route("/<int:salary_id>/edit", methods=["GET", "POST"])
def edit(salary_id):
    s = db.session.get(SalaryStructure, salary_id) or abort(404)
    form = SalaryForm(obj=s)
    form.employee_id.choices = employee_choices(None, current_only=False)
    if form.validate_on_submit() and not _duplicate(form, s.id):
        _apply(s, form)
        db.session.commit()
        flash(f"Salary updated for {s.employee.full_name}.", "success")
        return redirect(safe_next(url_for("hr_salaries.index")))
    return _render(form, s)


@salaries_bp.route("/<int:salary_id>/delete", methods=["POST"])
def delete(salary_id):
    s = db.session.get(SalaryStructure, salary_id) or abort(404)
    emp_id = s.employee_id
    db.session.delete(s)
    db.session.commit()
    flash("Salary row deleted. Payslips already generated keep their figures.", "success")
    return redirect(url_for("hr_employees.view", emp_id=emp_id) + "#salary")
