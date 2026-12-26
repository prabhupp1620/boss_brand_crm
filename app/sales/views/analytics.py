from datetime import datetime

from flask import Blueprint, render_template, request

from ...calling import MANAGE_ROLES, guard
from ..services import analytics, analytics_period

analytics_bp = Blueprint("analytics", __name__, url_prefix="/analytics")
guard(analytics_bp, MANAGE_ROLES)

PERIODS = (("30d", "Last 30 days"), ("month", "This month"), ("90d", "Last 90 days"), ("fy", "This financial year"),
           ("12m", "Last 12 months"))


def _date(raw):
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date() if raw else None
    except ValueError:
        return None


@analytics_bp.route("/")
def index():
    name = request.args.get("period", "90d")
    start, end = analytics_period(name, _date(request.args.get("from")), _date(request.args.get("to")))
    return render_template("sales/analytics.html", a=analytics(start, end), start=start, end=end, period=name,
                           periods=PERIODS)
