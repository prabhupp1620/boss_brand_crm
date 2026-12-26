from datetime import datetime, time, timedelta

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...extensions import db
from .. import can_manage, guard
from ..models import FollowUp
from ..services import now
from . import PER_PAGE, rm_users, safe_next

followups_bp = Blueprint("calling_followups", __name__, url_prefix="/calling/followups")
guard(followups_bp)

TABS = ("overdue", "today", "upcoming", "done")


def _get(fid) -> FollowUp:
    f = db.session.get(FollowUp, fid) or abort(404)
    if can_manage() or f.user_id == current_user.id or f.customer.owner_id == current_user.id:
        return f
    abort(403)


@followups_bp.route("/")
def index():
    t = now()
    sod, eod = datetime.combine(t.date(), time.min), datetime.combine(t.date(), time.max)
    rm = request.args.get("rm", 0, type=int) if can_manage() else current_user.id
    tab = request.args.get("tab", "overdue")
    if tab not in TABS:
        tab = "overdue"

    def base():
        stmt = db.select(FollowUp)
        return stmt.where(FollowUp.user_id == rm) if rm else stmt

    conds = {
        "overdue": (FollowUp.status == "open", FollowUp.due_at < t),
        "today": (FollowUp.status == "open", FollowUp.due_at.between(t, eod)),
        "upcoming": (FollowUp.status == "open", FollowUp.due_at > eod),
        "done": (FollowUp.status.in_(("done", "cancelled")), FollowUp.done_at >= sod - timedelta(days=30)),
    }
    counts = {k: db.session.scalar(db.select(db.func.count()).select_from(base().where(*v).subquery())) for k, v in conds.items()}
    order = FollowUp.done_at.desc() if tab == "done" else FollowUp.due_at
    pagination = db.paginate(base().where(*conds[tab]).order_by(order), page=request.args.get("page", 1, type=int),
                             per_page=PER_PAGE, error_out=False)
    return render_template(
        "calling/followups.html", pagination=pagination, items=pagination.items, tab=tab, counts=counts, rm=rm,
        rms=rm_users() if can_manage() else [], now=t,
    )


@followups_bp.route("/<int:fid>/done", methods=["POST"])
def done(fid):
    f = _get(fid)
    f.status, f.done_at = "done", now()
    db.session.commit()
    flash(f"Follow-up with {f.customer.name} marked done.", "success")
    return redirect(safe_next(url_for("calling_followups.index")))


@followups_bp.route("/<int:fid>/cancel", methods=["POST"])
def cancel(fid):
    f = _get(fid)
    f.status, f.done_at = "cancelled", now()
    db.session.commit()
    flash("Follow-up cancelled.", "success")
    return redirect(safe_next(url_for("calling_followups.index")))


@followups_bp.route("/<int:fid>/snooze", methods=["POST"])
def snooze(fid):
    f = _get(fid)
    t = now()
    when = request.form.get("when", "1h")
    if when == "tomorrow":
        f.due_at = datetime.combine(t.date() + timedelta(days=1), time(10, 0))
    else:
        f.due_at = t.replace(second=0) + timedelta(hours=1)
    f.status = "open"
    db.session.commit()
    flash(f"Follow-up moved to {f.due_at:%d %b, %I:%M %p}.", "success")
    return redirect(safe_next(url_for("calling_followups.index")))
