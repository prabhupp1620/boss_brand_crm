from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...extensions import db
from ...models import User
from .. import can_manage, guard
from ..models import fmt_duration
from ..provider import settings
from ..services import active_call, agent_for, now, queue_for, start_call
from . import rm_users

queue_bp = Blueprint("calling_queue", __name__, url_prefix="/calling/queue")
guard(queue_bp)


@queue_bp.route("/")
def index():
    rm_id = request.args.get("rm", 0, type=int) if can_manage() else 0
    rm = db.session.get(User, rm_id) if rm_id else current_user
    items = queue_for(rm.id)
    return render_template(
        "calling/queue.html", items=items, rm=rm, own=rm.id == current_user.id, rms=rm_users() if can_manage() else [],
        agent=agent_for(current_user), busy=active_call(current_user), now=now(),
        retry={"gap": fmt_duration(settings()["retry_gap_minutes"] * 60), "max": settings()["max_attempts"]},
    )


@queue_bp.route("/next", methods=["POST"])
def call_next():
    items = queue_for(current_user.id, limit=1)
    if not items:
        flash("Your queue is empty — claim new customers from the claim board.", "success")
        return redirect(url_for("calling_queue.index"))
    customer = items[0]["customer"]
    call, error = start_call(customer, current_user)
    if error:
        flash(error, "error")
        if call is None:
            return redirect(url_for("calling_queue.index"))
    else:
        flash(f"Calling {customer.name} — {items[0]['reason'].lower()}. Your phone rings first.", "success")
    return redirect(url_for("calling_calls.view", call_id=call.id, then="queue"))
