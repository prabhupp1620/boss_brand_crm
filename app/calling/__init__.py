"""Calling module: claim customers, click-to-call through Doocti, call log,
recordings, follow-ups, a per-RM call queue and a team dashboard.

Wire-up is one call from the app factory: `register_calling(app)`.
"""
import click
from flask import flash, redirect, url_for
from flask_login import current_user

from ..extensions import db, login_manager

# Every CRM user can work customers; website customers (role "customer") cannot.
CALL_ROLES = ("admin", "manager", "staff")
# See every customer and RM, reassign, view the whole team's dashboard.
MANAGE_ROLES = ("admin", "manager")
# Caller ID numbers, agent profiles, webhook log.
SETTINGS_ROLES = ("admin",)


def can_call() -> bool:
    return current_user.is_authenticated and current_user.role in CALL_ROLES


def can_manage() -> bool:
    return current_user.is_authenticated and current_user.role in MANAGE_ROLES


def can_settings() -> bool:
    return current_user.is_authenticated and current_user.role in SETTINGS_ROLES


def guard(bp, roles=CALL_ROLES):
    @bp.before_request
    def _check_role():
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if current_user.role not in roles:
            flash("You don't have access to that section.", "error")
            return redirect(url_for("dashboard.index"))


def register_calling(app):
    from . import models
    from .models import fmt_duration, label
    from .phone import display_number
    from .services import due_count
    from .views.calls import calls_bp
    from .views.customers import customers_bp
    from .views.dashboard import dashboard_bp
    from .views.followups import followups_bp
    from .views.queue import queue_bp
    from .views.settings import settings_bp
    from .views.webhook import webhook_bp

    for bp in (customers_bp, calls_bp, followups_bp, queue_bp, dashboard_bp, settings_bp, webhook_bp):
        app.register_blueprint(bp)

    app.add_template_filter(fmt_duration, "duration")
    app.add_template_filter(label, "label")
    app.add_template_filter(display_number, "phone")

    @app.context_processor
    def inject_calling():
        access = {"call": can_call(), "manage": can_manage(), "settings": can_settings()}
        due = 0
        if access["call"]:
            try:
                due = due_count(current_user.id)
            except Exception:  # tables not created yet (before `flask calls-init`)
                db.session.rollback()
        return {"call_access": access, "call_due": due}

    @app.cli.command("calls-init")
    def calls_init():
        """Create the calling tables (if missing) and import existing leads/enquiries as customers."""
        from .services import sync_customers

        from ..sales import create_tables

        n = create_tables(echo=lambda m: click.secho(m, fg="green"))
        click.secho(f"✓ {n} calling + sales tables created / verified.", fg="green")
        added = sync_customers()
        click.secho(f"✓ {added} leads / enquiries / accounts linked to customers.", fg="green")

    @app.cli.command("calls-demo")
    @click.option("--remove", is_flag=True, help="Delete the demo data instead of adding it.")
    def calls_demo(remove):
        """Add (or --remove) demo RMs, customers, calls and follow-ups."""
        from .demo import remove_demo, seed_demo

        (remove_demo if remove else seed_demo)(echo=click.echo)

    return models
