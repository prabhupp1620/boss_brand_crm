from decimal import Decimal

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...extensions import db
from ...models import Product
from ...sales.models import money
from ..forms import AdjustForm, ItemForm, TransferForm
from ..models import ITEM_KIND_LABELS, ITEM_KINDS, Item, PurchaseLine, PurchaseOrder, PO_OPEN, Reservation, StockLevel, StockMove, Supplier, qty
from ..services import StockError, active_warehouses, adjust, default_warehouse, post_move, transfer
from .common import csv_response, get_or_404, need_manager, page_args, protect

items_bp = Blueprint("erp_items", __name__, url_prefix="/inventory/items")
protect(items_bp)

PER_PAGE = 30


def _filtered():
    f = {"q": (request.args.get("q") or "").strip(), "kind": request.args.get("kind", ""),
         "show": request.args.get("show", ""), "supplier": request.args.get("supplier", 0, type=int)}
    stmt = db.select(Item)
    if f["show"] != "inactive":
        stmt = stmt.where(Item.is_active.is_(True))
    else:
        stmt = stmt.where(Item.is_active.is_(False))
    if f["kind"] in ITEM_KINDS:
        stmt = stmt.where(Item.kind == f["kind"])
    if f["supplier"]:
        stmt = stmt.where(Item.supplier_id == f["supplier"])
    if f["q"]:
        like = f"%{f['q']}%"
        stmt = stmt.where(db.or_(Item.sku.ilike(like), Item.name.ilike(like), Item.colour.ilike(like),
                                 Item.size.ilike(like), Item.hsn.ilike(like)))
    return stmt.order_by(Item.sku), f


@items_bp.route("/")
def index():
    stmt, f = _filtered()
    if f["show"] == "low":
        items = [i for i in db.session.scalars(stmt) if i.is_low]
        pagination = None
    else:
        pagination = db.paginate(stmt, page=request.args.get("page", 1, type=int), per_page=PER_PAGE, error_out=False)
        items = pagination.items
    counts = dict(db.session.execute(db.select(Item.kind, db.func.count(Item.id))
                                     .where(Item.is_active.is_(True)).group_by(Item.kind)).all())
    suppliers = db.session.scalars(db.select(Supplier).where(Supplier.is_active.is_(True)).order_by(Supplier.name)).all()
    return render_template("erp/items/index.html", items=items, pagination=pagination, f=f, args=page_args(),
                           counts=counts, kinds=ITEM_KIND_LABELS, suppliers=suppliers)


@items_bp.route("/export.csv")
def export():
    stmt, _ = _filtered()
    rows = [[i.sku, i.name, i.kind_label, i.colour or "", i.size or "", i.unit, i.hsn or "", i.gst_rate, i.on_hand,
             i.reserved, i.available, i.reorder_level, i.avg_cost, i.stock_value, i.supplier.name if i.supplier else ""]
            for i in db.session.scalars(stmt.limit(20000))]
    return csv_response("stock-items", ["SKU", "Name", "Type", "Colour", "Size", "Unit", "HSN", "GST %", "On hand",
                                        "Reserved", "Available", "Reorder level", "Avg cost", "Stock value", "Supplier"], rows)


def _choices(form, creating):
    form.product_id.choices = [(0, "— not linked —")] + [
        (p.id, p.name) for p in db.session.scalars(db.select(Product).order_by(Product.name))]
    form.supplier_id.choices = [(0, "— none —")] + [
        (s.id, s.name) for s in db.session.scalars(db.select(Supplier).where(Supplier.is_active.is_(True)).order_by(Supplier.name))]
    if creating:
        form.opening_warehouse.choices = [(w.id, f"{w.code} · {w.name}") for w in active_warehouses()]
    else:
        del form.opening_qty, form.opening_cost, form.opening_warehouse


def _apply(item, form):
    item.sku = form.sku.data.strip().upper()
    item.name = form.name.data.strip()
    item.kind, item.unit = form.kind.data, form.unit.data
    item.colour = (form.colour.data or "").strip() or None
    item.size = (form.size.data or "").strip() or None
    item.product_id = form.product_id.data or None
    item.supplier_id = form.supplier_id.data or None
    item.hsn = (form.hsn.data or "").strip() or None
    item.gst_rate = money(form.gst_rate.data)
    item.reorder_level = qty(form.reorder_level.data)
    item.reorder_qty = qty(form.reorder_qty.data)
    item.notes = (form.notes.data or "").strip() or None
    item.is_active = form.is_active.data


def _sku_taken(sku, item_id=None):
    stmt = db.select(Item.id).where(Item.sku == sku.strip().upper())
    if item_id:
        stmt = stmt.where(Item.id != item_id)
    return db.session.scalar(stmt) is not None


@items_bp.route("/new", methods=["GET", "POST"])
def create():
    form = ItemForm()
    _choices(form, creating=True)
    if not form.opening_warehouse.choices:
        flash("Add a warehouse first — stock has to live somewhere.", "warning")
        return redirect(url_for("erp_warehouses.create"))
    if request.method == "GET":
        wh = default_warehouse()
        form.opening_warehouse.data = wh.id if wh else None
        form.supplier_id.data = request.args.get("supplier", 0, type=int)
    if form.validate_on_submit():
        if _sku_taken(form.sku.data):
            form.sku.errors.append("Another item already uses this SKU.")
        else:
            item = Item()
            _apply(item, form)
            db.session.add(item)
            db.session.flush()
            opening = qty(form.opening_qty.data)
            if opening > 0:
                post_move(item, form.opening_warehouse.data, opening, "opening", current_user,
                          unit_cost=form.opening_cost.data or 0, note="Opening stock")
            db.session.commit()
            flash(f"Item {item.sku} added" + (f" with {opening:g} {item.unit} opening stock." if opening > 0 else "."), "success")
            return redirect(url_for("erp_items.view", item_id=item.id))
    return render_template("erp/items/form.html", form=form, item=None)


@items_bp.route("/<int:item_id>/edit", methods=["GET", "POST"])
def edit(item_id):
    item = get_or_404(Item, item_id)
    form = ItemForm(obj=item)
    _choices(form, creating=False)
    if request.method == "GET":
        form.product_id.data, form.supplier_id.data = item.product_id or 0, item.supplier_id or 0
    if form.validate_on_submit():
        if _sku_taken(form.sku.data, item.id):
            form.sku.errors.append("Another item already uses this SKU.")
        else:
            _apply(item, form)
            db.session.commit()
            flash(f"Item {item.sku} saved.", "success")
            return redirect(url_for("erp_items.view", item_id=item.id))
    return render_template("erp/items/form.html", form=form, item=item)


@items_bp.route("/<int:item_id>")
def view(item_id):
    item = get_or_404(Item, item_id)
    whs = active_warehouses()
    choices = [(w.id, f"{w.code} · {w.name}") for w in whs]
    aform, tform = AdjustForm(), TransferForm()
    aform.warehouse_id.choices = tform.from_id.choices = tform.to_id.choices = choices
    if len(choices) > 1:
        tform.to_id.data = choices[1][0]
    levels = {l.warehouse_id: l for l in item.levels}
    moves = db.session.scalars(db.select(StockMove).filter_by(item_id=item.id)
                               .order_by(StockMove.at.desc(), StockMove.id.desc()).limit(60)).all()
    reservations = db.session.scalars(db.select(Reservation).filter_by(item_id=item.id, status="active")
                                      .order_by(Reservation.id)).all()
    incoming = db.session.scalars(db.select(PurchaseLine).join(PurchaseOrder).where(
        PurchaseLine.item_id == item.id, PurchaseOrder.status.in_(PO_OPEN))).all()
    incoming = [l for l in incoming if l.pending > 0]
    return render_template("erp/items/view.html", item=item, warehouses=whs, levels=levels, moves=moves,
                           reservations=reservations, incoming=incoming, aform=aform, tform=tform,
                           incoming_qty=sum((l.pending for l in incoming), Decimal(0)))


@items_bp.route("/<int:item_id>/adjust", methods=["POST"])
def adjust_stock(item_id):
    item = get_or_404(Item, item_id)
    back = url_for("erp_items.view", item_id=item.id)
    denied = need_manager(back)
    if denied:
        return denied
    form = AdjustForm()
    form.warehouse_id.choices = [(w.id, w.code) for w in active_warehouses()]
    if not form.validate_on_submit():
        for errs in form.errors.values():
            for e in errs:
                flash(e, "error")
        return redirect(back)
    try:
        move = adjust(item, form.warehouse_id.data, form.mode.data, form.amount.data, current_user, form.note.data.strip())
    except StockError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(back)
    db.session.commit()
    flash(f"{item.sku}: {'+' if move.quantity > 0 else ''}{move.quantity:g} {item.unit}. Now {move.balance:g} in {move.warehouse.code}.", "success")
    return redirect(back)


@items_bp.route("/<int:item_id>/transfer", methods=["POST"])
def transfer_stock(item_id):
    item = get_or_404(Item, item_id)
    back = url_for("erp_items.view", item_id=item.id)
    form = TransferForm()
    form.from_id.choices = form.to_id.choices = [(w.id, w.code) for w in active_warehouses()]
    if not form.validate_on_submit():
        flash("Enter a quantity above zero.", "error")
        return redirect(back)
    try:
        transfer(item, form.from_id.data, form.to_id.data, form.amount.data, current_user, (form.note.data or "").strip())
    except StockError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(back)
    db.session.commit()
    flash(f"Moved {qty(form.amount.data):g} {item.unit} of {item.sku}.", "success")
    return redirect(back)


@items_bp.route("/<int:item_id>/delete", methods=["POST"])
def delete(item_id):
    item = get_or_404(Item, item_id)
    back = url_for("erp_items.view", item_id=item.id)
    denied = need_manager(back)
    if denied:
        return denied
    used = db.session.scalar(db.select(StockMove.id).filter_by(item_id=item.id).limit(1)) or \
        db.session.scalar(db.select(PurchaseLine.id).filter_by(item_id=item.id).limit(1)) or \
        db.session.scalar(db.select(Reservation.id).filter_by(item_id=item.id).limit(1))
    if used:
        flash("This item has stock history or purchase orders. Mark it inactive instead.", "error")
        return redirect(back)
    sku = item.sku
    db.session.execute(db.delete(StockLevel).where(StockLevel.item_id == item.id))
    db.session.delete(item)
    db.session.commit()
    flash(f"Item {sku} deleted.", "success")
    return redirect(url_for("erp_items.index"))
