from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ...extensions import db
from .. import guard
from ..forms import DesignationForm
from ..models import Designation, Employee
from . import clean, department_choices

designations_bp = Blueprint("hr_designations", __name__, url_prefix="/hr/designations")
guard(designations_bp)


def _title_taken(form, exclude_id=None):
    stmt = db.select(Designation.id).where(Designation.title == form.title.data.strip())
    if exclude_id:
        stmt = stmt.where(Designation.id != exclude_id)
    if db.session.scalar(stmt):
        form.title.errors.append("Already in use.")
        return True
    return False


def _apply(des, form):
    des.title = form.title.data.strip()
    des.department_id = form.department_id.data or None
    des.description = clean(form.description.data)
    des.is_active = form.is_active.data


@designations_bp.route("/")
def index():
    q = (request.args.get("q") or "").strip()
    stmt = db.select(Designation).order_by(Designation.title)
    if q:
        stmt = stmt.where(Designation.title.ilike(f"%{q}%"))
    designations = db.session.scalars(stmt).all()
    counts = dict(db.session.execute(
        db.select(Employee.designation_id, db.func.count(Employee.id))
        .where(Employee.status != "exited").group_by(Employee.designation_id)
    ).all())
    return render_template("hr/designations/index.html", designations=designations, counts=counts, q=q)


@designations_bp.route("/new", methods=["GET", "POST"])
def create():
    form = DesignationForm()
    form.department_id.choices = department_choices("Any department")
    if form.validate_on_submit() and not _title_taken(form):
        des = Designation()
        _apply(des, form)
        db.session.add(des)
        db.session.commit()
        flash(f"Designation “{des.title}” created.", "success")
        return redirect(url_for("hr_designations.index"))
    return render_template("hr/form.html", form=form, title="New designation",
                           subtitle="A job title employees can hold",
                           back=("Designations", url_for("hr_designations.index")))


@designations_bp.route("/<int:des_id>/edit", methods=["GET", "POST"])
def edit(des_id):
    des = db.session.get(Designation, des_id) or abort(404)
    form = DesignationForm(obj=des)
    form.department_id.choices = department_choices("Any department")
    if request.method == "GET":
        form.department_id.data = des.department_id or 0
    if form.validate_on_submit() and not _title_taken(form, des.id):
        _apply(des, form)
        db.session.commit()
        flash(f"Designation “{des.title}” updated.", "success")
        return redirect(url_for("hr_designations.index"))
    return render_template("hr/form.html", form=form, title="Edit designation", subtitle=des.title,
                           back=("Designations", url_for("hr_designations.index")))


@designations_bp.route("/<int:des_id>/delete", methods=["POST"])
def delete(des_id):
    des = db.session.get(Designation, des_id) or abort(404)
    title = des.title
    db.session.execute(db.update(Employee).where(Employee.designation_id == des.id).values(designation_id=None))
    db.session.delete(des)
    db.session.commit()
    flash(f"Designation “{title}” deleted.", "success")
    return redirect(url_for("hr_designations.index"))
