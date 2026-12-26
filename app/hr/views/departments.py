from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ...extensions import db
from .. import guard
from ..forms import DepartmentForm
from ..models import Department, Designation, Employee
from . import clean, employee_choices

departments_bp = Blueprint("hr_departments", __name__, url_prefix="/hr/departments")
guard(departments_bp)


def _name_taken(form, exclude_id=None):
    for col, field in ((Department.name, form.name), (Department.code, form.code)):
        value = clean(field.data)
        if not value:
            continue
        stmt = db.select(Department.id).where(col == value)
        if exclude_id:
            stmt = stmt.where(Department.id != exclude_id)
        if db.session.scalar(stmt):
            field.errors.append("Already in use.")
            return True
    return False


def _apply(dept, form):
    dept.name = form.name.data.strip()
    dept.code = clean(form.code.data) and form.code.data.strip().upper()
    dept.head_id = form.head_id.data or None
    dept.description = clean(form.description.data)
    dept.is_active = form.is_active.data


@departments_bp.route("/")
def index():
    q = (request.args.get("q") or "").strip()
    stmt = db.select(Department).order_by(Department.name)
    if q:
        stmt = stmt.where(db.or_(Department.name.ilike(f"%{q}%"), Department.code.ilike(f"%{q}%")))
    departments = db.session.scalars(stmt).all()
    counts = dict(db.session.execute(
        db.select(Employee.department_id, db.func.count(Employee.id))
        .where(Employee.status != "exited").group_by(Employee.department_id)
    ).all())
    return render_template("hr/departments/index.html", departments=departments, counts=counts, q=q)


@departments_bp.route("/new", methods=["GET", "POST"])
def create():
    form = DepartmentForm()
    form.head_id.choices = employee_choices("No head assigned")
    if form.validate_on_submit() and not _name_taken(form):
        dept = Department()
        _apply(dept, form)
        db.session.add(dept)
        db.session.commit()
        flash(f"Department “{dept.name}” created.", "success")
        return redirect(url_for("hr_departments.index"))
    return render_template("hr/form.html", form=form, title="New department",
                           subtitle="Group employees for reporting and approvals",
                           back=("Departments", url_for("hr_departments.index")))


@departments_bp.route("/<int:dept_id>/edit", methods=["GET", "POST"])
def edit(dept_id):
    dept = db.session.get(Department, dept_id) or abort(404)
    form = DepartmentForm(obj=dept)
    form.head_id.choices = employee_choices("No head assigned", include_id=dept.head_id)
    if request.method == "GET":
        form.head_id.data = dept.head_id or 0
    if form.validate_on_submit() and not _name_taken(form, dept.id):
        _apply(dept, form)
        db.session.commit()
        flash(f"Department “{dept.name}” updated.", "success")
        return redirect(url_for("hr_departments.index"))
    return render_template("hr/form.html", form=form, title="Edit department", subtitle=dept.name,
                           back=("Departments", url_for("hr_departments.index")))


@departments_bp.route("/<int:dept_id>/delete", methods=["POST"])
def delete(dept_id):
    dept = db.session.get(Department, dept_id) or abort(404)
    name = dept.name
    # Employees and designations keep their records; only the link is cleared.
    db.session.execute(db.update(Employee).where(Employee.department_id == dept.id).values(department_id=None))
    db.session.execute(db.update(Designation).where(Designation.department_id == dept.id).values(department_id=None))
    db.session.delete(dept)
    db.session.commit()
    flash(f"Department “{name}” deleted.", "success")
    return redirect(url_for("hr_departments.index"))
