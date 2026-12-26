"""Small helpers shared by the ERP views."""
import csv
import io
from datetime import datetime

from flask import Response, abort, flash, redirect, request, url_for

from ...calling import guard
from ...calling.services import now
from .. import ERP_ROLES, can_erp_manage


def protect(bp):
    guard(bp, ERP_ROLES)


def need_manager(back=None):
    """Abort the action for staff; returns a redirect response or None."""
    if can_erp_manage():
        return None
    flash("Only an admin or manager can do that.", "error")
    return redirect(back or request.referrer or url_for("erp_overview.index"))


def parse_date(raw):
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date() if raw else None
    except ValueError:
        return None


def csv_response(name, header, rows):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(header)
    w.writerows(rows)
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={name}-{now():%Y%m%d}.csv"})


def get_or_404(model, pk):
    from ...extensions import db
    return db.session.get(model, pk) or abort(404)


def page_args():
    return {k: v for k, v in request.args.items() if k != "page" and v}
