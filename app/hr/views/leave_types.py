from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ...extensions import db
from .. import guard
from ..forms import LeaveTypeForm
from ..models import LeaveRequest, LeaveType
from . import clean

leave_types_bp = Blueprint("hr_leave_types", __name__, url_prefix="/hr/leave-types")
guard(leave_types_bp)


def _taken(form, exclude_id=None):
    for col, field in ((LeaveType.name, form.name), (LeaveType.code, form.code)):
        value = field.data.strip() if col is LeaveType.name else field.data.strip().upper()
        stmt = db.select(LeaveType.id).where(col == value)
        if exclude_id:
            stmt = stmt.where(LeaveType.id != exclude_id)
        if db.session.scalar(stmt):
            field.errors.append("Already in use.")
            return True
    return False


def _apply(lt, form):
    lt.name = form.name.data.strip()
    lt.code = form.code.data.strip().upper()
    lt.days_per_year = form.days_per_year.data or 0
    lt.is_paid = form.is_paid.data
    lt.is_active = form.is_active.data
    lt.description = clean(form.description.data)


@leave_types_bp.route("/")
def index():
    types = db.session.scalars(db.select(LeaveType).order_by(LeaveType.name)).all()
    usage = dict(db.session.execute(
        db.select(LeaveRequest.leave_type_id, db.func.count(LeaveRequest.id)).group_by(LeaveRequest.leave_type_id)
    ).all())
    return render_template("hr/leave_types/index.html", types=types, usage=usage)


@leave_types_bp.route("/new", methods=["GET", "POST"])
def create():
    form = LeaveTypeForm()
    if form.validate_on_submit() and not _taken(form):
        lt = LeaveType()
        _apply(lt, form)
        db.session.add(lt)
        db.session.commit()
        flash(f"Leave type “{lt.name}” created.", "success")
        return redirect(url_for("hr_leave_types.index"))
    return render_template("hr/form.html", form=form, title="New leave type",
                           subtitle="Yearly quota every employee gets by default",
                           back=("Leave types", url_for("hr_leave_types.index")),
                           hints={"days_per_year": "Override per employee from Leave balances.",
                                  "is_paid": "Unpaid leave has no quota and is deducted from salary as loss of pay."})


@leave_types_bp.route("/<int:type_id>/edit", methods=["GET", "POST"])
def edit(type_id):
    lt = db.session.get(LeaveType, type_id) or abort(404)
    form = LeaveTypeForm(obj=lt)
    if form.validate_on_submit() and not _taken(form, lt.id):
        _apply(lt, form)
        db.session.commit()
        flash(f"Leave type “{lt.name}” updated.", "success")
        return redirect(url_for("hr_leave_types.index"))
    return render_template("hr/form.html", form=form, title="Edit leave type", subtitle=lt.name,
                           back=("Leave types", url_for("hr_leave_types.index")))


@leave_types_bp.route("/<int:type_id>/toggle", methods=["POST"])
def toggle(type_id):
    lt = db.session.get(LeaveType, type_id) or abort(404)
    lt.is_active = not lt.is_active
    db.session.commit()
    flash(f"“{lt.name}” {'enabled' if lt.is_active else 'disabled'}.", "success")
    return redirect(url_for("hr_leave_types.index"))


@leave_types_bp.route("/<int:type_id>/delete", methods=["POST"])
def delete(type_id):
    lt = db.session.get(LeaveType, type_id) or abort(404)
    if db.session.scalar(db.select(LeaveRequest.id).filter_by(leave_type_id=lt.id).limit(1)):
        flash(f"“{lt.name}” has leave requests on record — disable it instead.", "error")
        return redirect(url_for("hr_leave_types.index"))
    name = lt.name
    db.session.delete(lt)
    db.session.commit()
    flash(f"Leave type “{name}” deleted.", "success")
    return redirect(url_for("hr_leave_types.index"))
