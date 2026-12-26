from datetime import datetime

from flask import Blueprint, render_template, request
from flask_login import current_user

from .. import can_manage, guard
from ..services import dashboard_stats, now, period, sync_customers
from . import rm_users

dashboard_bp = Blueprint("calling_dashboard", __name__, url_prefix="/calling/dashboard")
guard(dashboard_bp)

PERIODS = (("today", "Today"), ("7d", "Last 7 days"), ("30d", "Last 30 days"), ("month", "This month"), ("90d", "Last 90 days"))


def _date(raw):
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date() if raw else None
    except ValueError:
        return None


@dashboard_bp.route("/")
def index():
    sync_customers()
    name = request.args.get("period", "7d")
    start, end = period(name, _date(request.args.get("from")), _date(request.args.get("to")))
    if name == "custom" and not (request.args.get("from") and request.args.get("to")):
        name = "7d"
    rm = request.args.get("rm", 0, type=int) if can_manage() else current_user.id
    stats = dashboard_stats(start, end, [rm] if rm else None)
    return render_template(
        "calling/dashboard.html", s=stats, start=start, end=end, period=name, periods=PERIODS, rm=rm,
        rms=rm_users() if can_manage() else [], today=now(),
    )
