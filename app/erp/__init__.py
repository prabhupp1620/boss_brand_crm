"""ERP: inventory & warehouse (`inv_*`) and purchasing & suppliers (`pur_*`).

Wire-up is one call from the app factory: `register_erp(app)`.

Access: admin, manager and staff can see stock, record receipts and
reservations. Stock adjustments, sending/cancelling purchase orders, supplier
bills and payments and any deletion need admin or manager.
"""
import click
from flask_login import current_user

from ..extensions import db

ERP_ROLES = ("admin", "manager", "staff")
ERP_MANAGE_ROLES = ("admin", "manager")


def can_erp() -> bool:
    return current_user.is_authenticated and current_user.role in ERP_ROLES


def can_erp_manage() -> bool:
    return current_user.is_authenticated and current_user.role in ERP_MANAGE_ROLES


def register_erp(app):
    from . import models  # noqa: F401
    from .views.bills import bills_bp
    from .views.items import items_bp
    from .views.overview import overview_bp
    from .views.purchase_orders import purchase_orders_bp
    from .views.receipts import receipts_bp
    from .views.stock import stock_bp
    from .views.suppliers import suppliers_bp
    from .views.warehouses import warehouses_bp

    for bp in (overview_bp, items_bp, stock_bp, warehouses_bp, suppliers_bp, purchase_orders_bp, receipts_bp, bills_bp):
        app.register_blueprint(bp)

    def fmt_qty(value):
        """12.000 -> 12, 2.500 -> 2.5"""
        if value in (None, ""):
            return "—"
        return f"{value:,.3f}".rstrip("0").rstrip(".")

    app.add_template_filter(fmt_qty, "qty")

    @app.context_processor
    def inject_erp():
        access = {"erp": can_erp(), "manage": can_erp_manage()}
        low = 0
        if access["erp"]:
            try:
                from .services import low_stock_count
                low = low_stock_count()
            except Exception:  # tables not created yet (before `flask erp-init`)
                db.session.rollback()
        return {"erp_access": access, "erp_low_stock": low}

    @app.cli.command("erp-init")
    def erp_init():
        """Create the inventory and purchasing tables, plus a default warehouse."""
        from ..sales import create_tables
        from .models import Warehouse

        n = create_tables(echo=lambda m: click.secho(m, fg="green"))
        click.secho(f"✓ {n} calling + sales + inventory + purchasing tables created / verified.", fg="green")
        if not db.session.scalar(db.select(Warehouse.id).limit(1)):
            db.session.add(Warehouse(code="MAIN", name="Main warehouse", is_default=True))
            db.session.commit()
            click.secho("✓ Default warehouse MAIN added — rename it under Inventory → Warehouses.", fg="green")

    @app.cli.command("erp-demo")
    @click.option("--remove", is_flag=True, help="Delete the demo stock, suppliers and purchase orders instead.")
    def erp_demo(remove):
        """Add (or --remove) sample warehouses, items, suppliers, POs, receipts and bills (local only)."""
        from .demo import remove_demo, seed_demo

        (remove_demo if remove else seed_demo)(echo=click.echo)
