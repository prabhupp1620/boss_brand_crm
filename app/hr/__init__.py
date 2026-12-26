"""HR module: employees, departments, attendance, leave and payroll.

Wire-up is one call from the app factory: `register_hr(app)`.
"""
from decimal import Decimal, InvalidOperation

import click
from flask import flash, redirect, url_for
from flask_login import current_user

from ..extensions import db, login_manager

# Who sees what. HR covers people, attendance and leave; payroll covers salary
# figures, payslips and bank details.
HR_ROLES = ("admin", "manager")
PAYROLL_ROLES = ("admin",)

DEFAULT_LEAVE_TYPES = (
    ("Casual leave", "CL", 12, True),
    ("Sick leave", "SL", 12, True),
    ("Earned leave", "EL", 15, True),
    ("Leave without pay", "LWP", 0, False),
)


def can_hr() -> bool:
    return current_user.is_authenticated and current_user.role in HR_ROLES


def can_payroll() -> bool:
    return current_user.is_authenticated and current_user.role in PAYROLL_ROLES


def guard(bp, roles=HR_ROLES):
    """Gate every route on a blueprint to the given roles."""

    @bp.before_request
    def _check_role():
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if current_user.role not in roles:
            flash("You don't have access to that section.", "error")
            return redirect(url_for("dashboard.index"))


def inr(value, symbol=True) -> str:
    """₹1,23,456.00 — Indian digit grouping."""
    if value is None or value == "":
        return "—"
    try:
        d = Decimal(value).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        return str(value)
    sign = "-" if d < 0 else ""
    whole, frac = f"{abs(d):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}{'₹' if symbol else ''}{whole}.{frac}"


def register_hr(app):
    from . import models  # noqa: F401 - registers the tables
    from .services import fmt_days
    from .views.attendance import attendance_bp
    from .views.departments import departments_bp
    from .views.designations import designations_bp
    from .views.employees import employees_bp
    from .views.holidays import holidays_bp
    from .views.leave_types import leave_types_bp
    from .views.leaves import leaves_bp
    from .views.overview import overview_bp
    from .views.payroll import payroll_bp
    from .views.salaries import salaries_bp

    for bp in (overview_bp, employees_bp, departments_bp, designations_bp, attendance_bp,
               leaves_bp, leave_types_bp, holidays_bp, salaries_bp, payroll_bp):
        app.register_blueprint(bp)

    app.add_template_filter(inr, "inr")
    app.add_template_filter(fmt_days, "days")

    @app.context_processor
    def inject_hr():
        hr, payroll = can_hr(), can_payroll()
        pending = 0
        if hr:
            pending = db.session.scalar(
                db.select(db.func.count(models.LeaveRequest.id)).filter_by(status="pending")
            ) or 0
        return {"hr_access": {"hr": hr, "payroll": payroll}, "hr_pending_leaves": pending}

    @app.cli.command("hr-demo")
    @click.option("--remove", is_flag=True, help="Delete the demo data instead of adding it.")
    def hr_demo(remove):
        """Add (or --remove) a sample company: employees, leave, attendance, payroll."""
        from .demo import remove_demo, seed_demo

        (remove_demo if remove else seed_demo)(echo=click.echo)

    @app.cli.command("hr-init")
    def hr_init():
        """Create the HR tables (if missing) and default leave types."""
        tables = [t for name, t in db.metadata.tables.items() if name.startswith("hr_")]
        db.metadata.create_all(bind=db.engine, tables=tables)
        click.secho(f"✓ {len(tables)} HR tables created / verified.", fg="green")

        if not db.session.scalar(db.select(db.func.count(models.LeaveType.id))):
            for name, code, days, paid in DEFAULT_LEAVE_TYPES:
                db.session.add(models.LeaveType(name=name, code=code, days_per_year=days, is_paid=paid))
            db.session.commit()
            click.secho("✓ Default leave types added (CL, SL, EL, LWP).", fg="green")
