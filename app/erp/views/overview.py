from flask import Blueprint, render_template

from ...extensions import db
from ..models import PO_OPEN, Bill, Item, PurchaseOrder, Receipt, Reservation, StockMove
from ..services import low_stock_items, open_po_value, payables, stock_value, today
from .common import protect

overview_bp = Blueprint("erp_overview", __name__, url_prefix="/inventory")
protect(overview_bp)


@overview_bp.route("/")
def index():
    open_pos = db.session.scalars(db.select(PurchaseOrder).where(PurchaseOrder.status.in_(PO_OPEN))
                                  .order_by(PurchaseOrder.expected_date.is_(None), PurchaseOrder.expected_date)).all()
    due_bills = db.session.scalars(db.select(Bill).where(Bill.paid < Bill.total)
                                   .order_by(Bill.due_date.is_(None), Bill.due_date).limit(8)).all()
    return render_template(
        "erp/overview.html",
        value=stock_value(),
        items=db.session.scalar(db.select(db.func.count(Item.id)).where(Item.is_active.is_(True))) or 0,
        low=low_stock_items(),
        open_pos=open_pos,
        late_pos=[p for p in open_pos if p.is_late],
        incoming=open_po_value(),
        pay=payables(),
        due_bills=due_bills,
        reserved=db.session.scalar(db.select(db.func.count(Reservation.id)).where(Reservation.status == "active")) or 0,
        moves=db.session.scalars(db.select(StockMove).order_by(StockMove.at.desc(), StockMove.id.desc()).limit(10)).all(),
        receipts=db.session.scalars(db.select(Receipt).order_by(Receipt.id.desc()).limit(5)).all(),
        drafts=db.session.scalar(db.select(db.func.count(PurchaseOrder.id)).where(PurchaseOrder.status == "draft")) or 0,
        today=today(),
    )
