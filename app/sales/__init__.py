"""Sales module: companies, orders (from quotes or manual), analytics and settings.

Wire-up is one call from the app factory: `register_sales(app)`.
"""
import click
from sqlalchemy import inspect

from ..extensions import db


def create_tables(echo=print):
    """Create missing call_* and crm_* tables (they reference each other), and add
    columns that newer code expects on tables created by an earlier version."""
    tables = [t for name, t in db.metadata.tables.items() if name.startswith(("call_", "crm_", "inv_", "pur_"))]
    db.metadata.create_all(bind=db.engine, tables=tables)
    cols = {c["name"] for c in inspect(db.engine).get_columns("call_customers")}
    if "company_id" not in cols:
        with db.engine.begin() as conn:
            conn.execute(db.text("ALTER TABLE call_customers ADD COLUMN company_id INT NULL AFTER company, "
                                 "ADD INDEX ix_call_customers_company_id (company_id), "
                                 "ADD CONSTRAINT fk_call_customers_company FOREIGN KEY (company_id) "
                                 "REFERENCES crm_companies (id) ON DELETE SET NULL"))
        echo("✓ Added call_customers.company_id")
    return len(tables)


def register_sales(app):
    from . import models  # noqa: F401
    from .models import PAYMENT_MODE_LABELS
    from .views.analytics import analytics_bp
    from .views.companies import companies_bp
    from .views.orders import orders_bp
    from .views.settings import settings_bp

    for bp in (companies_bp, orders_bp, analytics_bp, settings_bp):
        app.register_blueprint(bp)

    app.add_template_filter(lambda m: PAYMENT_MODE_LABELS.get(m, m), "pay_mode")

    from decimal import ROUND_HALF_UP, Decimal

    from ..hr import inr

    def inr0(value):
        """₹1,23,457 — whole rupees, for charts where paise are noise."""
        if value in (None, ""):
            return "—"
        return inr(Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP))[:-3]

    app.add_template_filter(inr0, "inr0")

    @app.cli.command("crm-init")
    def crm_init():
        """Create companies/orders/settings tables (and calling tables) and build companies from customers."""
        from ..calling.services import sync_customers
        from .services import sync_companies

        n = create_tables(echo=lambda m: click.secho(m, fg="green"))
        click.secho(f"✓ {n} calling + sales tables created / verified.", fg="green")
        click.secho(f"✓ {sync_customers()} leads / enquiries / accounts linked to customers.", fg="green")
        click.secho(f"✓ {sync_companies()} customers linked to companies.", fg="green")

    @app.cli.command("crm-demo")
    @click.option("--remove", is_flag=True, help="Delete the demo orders and companies instead of adding them.")
    def crm_demo(remove):
        """Add (or --remove) sample companies, orders and payments (needs `calls-demo` first)."""
        from .demo import remove_demo, seed_demo

        (remove_demo if remove else seed_demo)(echo=click.echo)
