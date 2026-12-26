from datetime import timedelta
from decimal import Decimal, InvalidOperation

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...calling.services import now
from ...extensions import db
from ...sales.models import OPEN_ORDER_STATUSES, Order, money
from ...sales.settings_store import business
from ..forms import PurchaseOrderForm
from ..models import PO_STATUSES, Item, PurchaseLine, PurchaseOrder, Supplier, qty
from ..services import active_warehouses, default_warehouse, next_number, refresh_po_status
from .common import csv_response, get_or_404, need_manager, page_args, parse_date, protect

purchase_orders_bp = Blueprint("erp_pos", __name__, url_prefix="/purchasing/orders")
protect(purchase_orders_bp)


def _filtered():
    f = {"q": (request.args.get("q") or "").strip(), "status": request.args.get("status", ""),
         "supplier": request.args.get("supplier", 0, type=int),
         "start": parse_date(request.args.get("from")), "end": parse_date(request.args.get("to"))}
    stmt = db.select(PurchaseOrder).join(Supplier, PurchaseOrder.supplier_id == Supplier.id)
    if f["status"] == "open":
        stmt = stmt.where(PurchaseOrder.status.in_(("sent", "partial")))
    elif f["status"] == "late":
        stmt = stmt.where(PurchaseOrder.status.in_(("sent", "partial")), PurchaseOrder.expected_date < now().date())
    elif f["status"] in PO_STATUSES:
        stmt = stmt.where(PurchaseOrder.status == f["status"])
    if f["supplier"]:
        stmt = stmt.where(PurchaseOrder.supplier_id == f["supplier"])
    if f["start"]:
        stmt = stmt.where(PurchaseOrder.order_date >= f["start"])
    if f["end"]:
        stmt = stmt.where(PurchaseOrder.order_date <= f["end"])
    if f["q"]:
        like = f"%{f['q']}%"
        stmt = stmt.where(db.or_(PurchaseOrder.number.ilike(like), Supplier.name.ilike(like)))
    return stmt.order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc()), f


@purchase_orders_bp.route("/")
def index():
    stmt, f = _filtered()
    pagination = db.paginate(stmt, page=request.args.get("page", 1, type=int), per_page=25, error_out=False)
    counts = dict(db.session.execute(db.select(PurchaseOrder.status, db.func.count(PurchaseOrder.id))
                                     .group_by(PurchaseOrder.status)).all())
    late = db.session.scalar(db.select(db.func.count(PurchaseOrder.id)).where(
        PurchaseOrder.status.in_(("sent", "partial")), PurchaseOrder.expected_date < now().date())) or 0
    suppliers = db.session.scalars(db.select(Supplier).order_by(Supplier.name)).all()
    return render_template("erp/pos/index.html", pos=pagination.items, pagination=pagination, f=f, args=page_args(),
                           counts=counts, late=late, statuses=PO_STATUSES, suppliers=suppliers)


@purchase_orders_bp.route("/export.csv")
def export():
    stmt, _ = _filtered()
    rows = [[p.number, p.order_date, p.expected_date or "", p.status, p.supplier.name, p.warehouse.code,
             p.subtotal, p.tax_total, p.shipping_charge, p.total, f"{p.received_pct}%",
             p.sales_order.number if p.sales_order else ""] for p in db.session.scalars(stmt.limit(20000))]
    return csv_response("purchase-orders", ["PO", "Date", "Expected", "Status", "Supplier", "Deliver to", "Subtotal",
                                            "GST", "Freight", "Total", "Received", "Sales order"], rows)


# --------------------------------------------------------------------------- create / edit

def _choices(form):
    form.supplier_id.choices = [(0, "— pick a supplier —")] + [
        (s.id, s.name) for s in db.session.scalars(db.select(Supplier).where(Supplier.is_active.is_(True)).order_by(Supplier.name))]
    form.warehouse_id.choices = [(w.id, f"{w.code} · {w.name}") for w in active_warehouses()]
    orders = db.session.scalars(db.select(Order).where(Order.status.in_(OPEN_ORDER_STATUSES))
                                .order_by(Order.order_date.desc()).limit(300)).all()
    form.sales_order_id.choices = [(0, "— stock, not for one order —")] + [
        (o.id, f"{o.number} · {o.company.name if o.company else (o.ship_name or '')}") for o in orders]


def _catalogue():
    items = db.session.scalars(db.select(Item).where(Item.is_active.is_(True)).order_by(Item.sku)).all()
    return items, {i.id: {"name": f"{i.name}{' · ' + i.variant if i.variant else ''}", "unit": i.unit,
                          "cost": float(i.last_cost or i.avg_cost or 0), "gst": float(i.gst_rate),
                          "reorder": float(i.reorder_qty or 0), "supplier": i.supplier_id} for i in items}


def _parse_lines():
    g = request.form.getlist
    lines, errors = [], []
    for i, (iid, desc, q, price, gst) in enumerate(zip(g("line_item"), g("line_desc"), g("line_qty"),
                                                       g("line_price"), g("line_gst")), 1):
        desc = (desc or "").strip()
        if not iid and not desc and not (q or "").strip():
            continue
        try:
            quantity, p, r = qty(Decimal(q or 0)), money(Decimal(price or 0)), money(Decimal(gst or 0))
        except InvalidOperation:
            errors.append(f"Line {i}: quantity, price and GST must be numbers.")
            continue
        item = db.session.get(Item, int(iid)) if (iid or "").isdigit() else None
        if not desc and item:
            desc = f"{item.name}{' · ' + item.variant if item.variant else ''}"
        if not desc:
            errors.append(f"Line {i}: pick an item or describe the service.")
        if quantity <= 0:
            errors.append(f"Line {i}: quantity must be more than 0.")
        if p < 0 or not (0 <= r <= 28):
            errors.append(f"Line {i}: price can't be negative and GST must be 0–28%.")
        lines.append(PurchaseLine(item_id=item.id if item else None, description=desc[:255], quantity=quantity,
                                  unit_price=p, gst_rate=r, sort_order=len(lines)))
    if not lines and not errors:
        errors.append("Add at least one line.")
    return lines, errors


def _apply(po, form, lines):
    po.supplier_id = form.supplier_id.data
    po.warehouse_id = form.warehouse_id.data
    po.sales_order_id = form.sales_order_id.data or None
    po.order_date, po.expected_date = form.order_date.data, form.expected_date.data
    po.shipping_charge = money(form.shipping_charge.data)
    po.notes = (form.notes.data or "").strip() or None
    po.internal_notes = (form.internal_notes.data or "").strip() or None
    po.lines[:] = []
    db.session.flush()
    for line in lines:
        po.lines.append(line)
    po.recalculate()


def _render(form, po, lines, title):
    items, catalogue = _catalogue()
    return render_template("erp/pos/form.html", form=form, po=po, lines=lines, title=title, items=items,
                           catalogue=catalogue)


@purchase_orders_bp.route("/new", methods=["GET", "POST"])
def create():
    form = PurchaseOrderForm()
    _choices(form)
    if not form.warehouse_id.choices:
        flash("Add a warehouse first.", "warning")
        return redirect(url_for("erp_warehouses.create"))
    lines = []
    if request.method == "GET":
        wh = default_warehouse()
        form.warehouse_id.data = wh.id if wh else None
        form.order_date.data = now().date()
        form.expected_date.data = now().date() + timedelta(days=7)
        form.shipping_charge.data = Decimal(0)
        form.sales_order_id.data = request.args.get("order", 0, type=int)
        form.supplier_id.data = request.args.get("supplier", 0, type=int)
        # "Order more" from an item, or "Reorder low stock" for a supplier.
        picks = []
        if request.args.get("item", type=int):
            it = db.session.get(Item, request.args.get("item", type=int))
            picks = [it] if it else []
        elif request.args.get("low") and form.supplier_id.data:
            from ..services import low_stock_items
            picks = [i for i in low_stock_items() if i.supplier_id == form.supplier_id.data]
        for it in picks:
            form.supplier_id.data = form.supplier_id.data or it.supplier_id or 0
            need = max(qty(it.reorder_qty), qty(it.reorder_level) - it.available, Decimal(1))
            lines.append(PurchaseLine(item_id=it.id, item=it, description=f"{it.name}{' · ' + it.variant if it.variant else ''}",
                                      quantity=need, unit_price=money(it.last_cost or it.avg_cost), gst_rate=it.gst_rate))
    if form.validate_on_submit():
        lines, errors = _parse_lines()
        if not errors:
            po = PurchaseOrder(number=next_number(PurchaseOrder, "PO"), status="draft", created_by_id=current_user.id)
            db.session.add(po)
            _apply(po, form, lines)
            db.session.commit()
            flash(f"Purchase order {po.number} saved as a draft — total ₹{po.total:,.2f}. Mark it sent when it goes to the supplier.", "success")
            return redirect(url_for("erp_pos.view", po_id=po.id))
        for e in errors:
            flash(e, "error")
    elif request.method == "POST":
        lines, _ = _parse_lines()
    return _render(form, None, lines, "New purchase order")


@purchase_orders_bp.route("/<int:po_id>/edit", methods=["GET", "POST"])
def edit(po_id):
    po = get_or_404(PurchaseOrder, po_id)
    if not po.editable:
        flash("Only draft or sent POs with nothing received can be edited.", "error")
        return redirect(url_for("erp_pos.view", po_id=po.id))
    form = PurchaseOrderForm(obj=po)
    _choices(form)
    if request.method == "GET":
        form.sales_order_id.data = po.sales_order_id or 0
    lines = po.lines
    if form.validate_on_submit():
        lines, errors = _parse_lines()
        if not errors:
            _apply(po, form, lines)
            db.session.commit()
            flash(f"{po.number} saved.", "success")
            return redirect(url_for("erp_pos.view", po_id=po.id))
        for e in errors:
            flash(e, "error")
    elif request.method == "POST":
        lines, _ = _parse_lines()
    return _render(form, po, lines, f"Edit {po.number}")


# --------------------------------------------------------------------------- view & actions

@purchase_orders_bp.route("/<int:po_id>")
def view(po_id):
    po = get_or_404(PurchaseOrder, po_id)
    biz = business()
    breakup, intra = po.tax_breakup(biz["state"])
    return render_template("erp/pos/view.html", po=po, breakup=breakup, intra=intra, biz=biz)


@purchase_orders_bp.route("/<int:po_id>/send", methods=["POST"])
def send(po_id):
    po = get_or_404(PurchaseOrder, po_id)
    back = url_for("erp_pos.view", po_id=po.id)
    denied = need_manager(back)
    if denied:
        return denied
    if po.status != "draft":
        flash("Only a draft can be marked sent.", "error")
        return redirect(back)
    po.status, po.sent_at = "sent", now()
    db.session.commit()
    flash(f"{po.number} marked as sent to {po.supplier.name}. Receive goods against it when they arrive.", "success")
    return redirect(back)


@purchase_orders_bp.route("/<int:po_id>/close", methods=["POST"])
def close(po_id):
    """Short-close: the rest isn't coming."""
    po = get_or_404(PurchaseOrder, po_id)
    back = url_for("erp_pos.view", po_id=po.id)
    denied = need_manager(back)
    if denied:
        return denied
    if po.status not in ("partial", "received"):
        flash("Close a PO once something has been received; cancel it otherwise.", "error")
        return redirect(back)
    po.status = "closed"
    po.internal_notes = ((po.internal_notes or "") + f"\nClosed {now():%d %b %Y} by {current_user.name}.").strip()
    db.session.commit()
    flash(f"{po.number} closed.", "success")
    return redirect(back)


@purchase_orders_bp.route("/<int:po_id>/reopen", methods=["POST"])
def reopen(po_id):
    po = get_or_404(PurchaseOrder, po_id)
    back = url_for("erp_pos.view", po_id=po.id)
    denied = need_manager(back)
    if denied:
        return denied
    if po.status != "closed":
        return redirect(back)
    po.status = "sent"
    refresh_po_status(po)
    db.session.commit()
    flash(f"{po.number} reopened.", "success")
    return redirect(back)


@purchase_orders_bp.route("/<int:po_id>/cancel", methods=["POST"])
def cancel(po_id):
    po = get_or_404(PurchaseOrder, po_id)
    back = url_for("erp_pos.view", po_id=po.id)
    denied = need_manager(back)
    if denied:
        return denied
    reason = (request.form.get("reason") or "").strip()
    if po.receipts:
        flash("Goods were received on this PO — close it instead of cancelling.", "error")
    elif po.status == "cancelled":
        pass
    elif not reason:
        flash("Say why the PO is cancelled.", "error")
    else:
        po.status, po.cancel_reason = "cancelled", reason[:255]
        db.session.commit()
        flash(f"{po.number} cancelled.", "success")
    return redirect(back)


@purchase_orders_bp.route("/<int:po_id>/delete", methods=["POST"])
def delete(po_id):
    po = get_or_404(PurchaseOrder, po_id)
    back = url_for("erp_pos.view", po_id=po.id)
    denied = need_manager(back)
    if denied:
        return denied
    if po.status != "draft":
        flash("Only drafts can be deleted. Cancel a sent PO instead.", "error")
        return redirect(back)
    number = po.number
    db.session.delete(po)
    db.session.commit()
    flash(f"{number} deleted.", "success")
    return redirect(url_for("erp_pos.index"))


@purchase_orders_bp.route("/<int:po_id>/print")
def print_view(po_id):
    po = get_or_404(PurchaseOrder, po_id)
    biz = business()
    breakup, intra = po.tax_breakup(biz["state"])
    return render_template("erp/pos/print.html", po=po, biz=biz, breakup=breakup, intra=intra)
