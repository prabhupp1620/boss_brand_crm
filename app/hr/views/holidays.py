from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ...extensions import db
from .. import guard
from ..forms import HolidayForm
from ..models import Holiday
from . import clean

holidays_bp = Blueprint("hr_holidays", __name__, url_prefix="/hr/holidays")
guard(holidays_bp)


def _date_taken(form, exclude_id=None):
    stmt = db.select(Holiday.id).where(Holiday.date == form.date.data)
    if exclude_id:
        stmt = stmt.where(Holiday.id != exclude_id)
    if db.session.scalar(stmt):
        form.date.errors.append("There is already a holiday on that date.")
        return True
    return False


def _apply(h, form):
    h.name = form.name.data.strip()
    h.date = form.date.data
    h.is_optional = form.is_optional.data
    h.note = clean(form.note.data)


@holidays_bp.route("/")
def index():
    year = request.args.get("year", date.today().year, type=int)
    holidays = db.session.scalars(
        db.select(Holiday).where(Holiday.date.between(date(year, 1, 1), date(year, 12, 31))).order_by(Holiday.date)
    ).all()
    years = sorted({d.year for d in db.session.scalars(db.select(Holiday.date))} | {date.today().year, year})
    return render_template("hr/holidays/index.html", holidays=holidays, year=year, years=years, today=date.today())


@holidays_bp.route("/new", methods=["GET", "POST"])
def create():
    form = HolidayForm()
    if form.validate_on_submit() and not _date_taken(form):
        h = Holiday()
        _apply(h, form)
        db.session.add(h)
        db.session.commit()
        flash(f"Holiday “{h.name}” added.", "success")
        return redirect(url_for("hr_holidays.index", year=h.date.year))
    return render_template("hr/form.html", form=form, title="New holiday",
                           subtitle="Holidays are skipped when counting leave days",
                           back=("Holidays", url_for("hr_holidays.index")))


@holidays_bp.route("/<int:holiday_id>/edit", methods=["GET", "POST"])
def edit(holiday_id):
    h = db.session.get(Holiday, holiday_id) or abort(404)
    form = HolidayForm(obj=h)
    if form.validate_on_submit() and not _date_taken(form, h.id):
        _apply(h, form)
        db.session.commit()
        flash(f"Holiday “{h.name}” updated.", "success")
        return redirect(url_for("hr_holidays.index", year=h.date.year))
    return render_template("hr/form.html", form=form, title="Edit holiday", subtitle=h.name,
                           back=("Holidays", url_for("hr_holidays.index", year=h.date.year)))


@holidays_bp.route("/<int:holiday_id>/delete", methods=["POST"])
def delete(holiday_id):
    h = db.session.get(Holiday, holiday_id) or abort(404)
    name, year = h.name, h.date.year
    db.session.delete(h)
    db.session.commit()
    flash(f"Holiday “{name}” deleted.", "success")
    return redirect(url_for("hr_holidays.index", year=year))
