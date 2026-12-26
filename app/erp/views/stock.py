from decimal import Decimal

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...extensions import db
from ...sales.models import Order, money
from ..forms import ReserveForm
from ..models import ITEM_KIND_LABELS, ITEM_KINDS, MOVE_KINDS, MOVE_LABELS, Item, Reservation, StockLevel, StockMove, Warehouse, qty
from ..services import StockError, active_warehouses, issue, release, reserve
from .common import csv_response, get_or_404, need_manager, page_args, parse_date, protect

stock_bp = Blueprint("erp_stock", __name__, url_prefix="/inventory/stock")
protect(stock_bp)


@stock_bp.route("/")
def levels():
    """Stock by warehouse: one row per item, one column per warehouse."""
    whs = active_warehouses()
    f = {"q": (request.args.get("q") or "").strip(), "kind": request.args.get("kind", ""),
         "nonzero": request.args.get("nonzero", "1")}
    stmt = db.select(Item).where(Item.is_active.is_(True))
    if f["kind"] in ITEM_KINDS:
        stmt = stmt.where(Item.kind == f["kind"])
    if f["q"]:
        like = f"%{f['q']}%"
        stmt = stmt.where(db.or_(Item.sku.ilike(like), Item.name.ilike(like), Item.colour.ilike(like)))
    items = db.session.scalars(stmt.order_by(Item.kind, Item.sku)).all()
    if f["nonzero"] == "1":
        items = [i for i in items if i.on_hand != 0 or i.reserved != 0]
    grid = {(l.item_id, l.warehouse_id): l for l in db.session.scalars(db.select(StockLevel))}
    totals = {"value": money(sum((i.stock_value for i in items), Decimal(0))), "items": len(items)}
    if request.args.get("format") == "csv":
        rows = [[i.sku, i.name, i.unit] + [qty(grid[(i.id, w.id)].on_hand) if (i.id, w.id) in grid else 0 for w in whs]
                + [i.on_hand, i.reserved, i.available, i.avg_cost, i.stock_value] for i in items]
        return csv_response("stock-levels", ["SKU", "Name", "Unit"] + [w.code for w in whs]
                            + ["On hand", "Reserved", "Available", "Avg cost", "Value"], rows)
    return render_template("erp/stock/levels.html", items=items, warehouses=whs, grid=grid, f=f, totals=totals,
                           kinds=ITEM_KIND_LABELS, args=page_args())


def _moves_filtered():
    f = {"item": request.args.get("item", 0, type=int), "warehouse": request.args.get("warehouse", 0, type=int),
         "kind": request.args.get("kind", ""), "q": (request.args.get("q") or "").strip(),
         "start": parse_date(request.args.get("from")), "end": parse_date(request.args.get("to"))}
    stmt = db.select(StockMove).join(Item, StockMove.item_id == Item.id)
    if f["item"]:
        stmt = stmt.where(StockMove.item_id == f["item"])
    if f["warehouse"]:
        stmt = stmt.where(StockMove.warehouse_id == f["warehouse"])
    if f["kind"] in MOVE_KINDS:
        stmt = stmt.where(StockMove.kind == f["kind"])
    if f["q"]:
        like = f"%{f['q']}%"
        stmt = stmt.where(db.or_(Item.sku.ilike(like), Item.name.ilike(like), StockMove.ref_label.ilike(like),
                                 StockMove.note.ilike(like)))
    if f["start"]:
        stmt = stmt.where(db.func.date(StockMove.at) >= f["start"])
    if f["end"]:
        stmt = stmt.where(db.func.date(StockMove.at) <= f["end"])
    return stmt.order_by(StockMove.at.desc(), StockMove.id.desc()), f


@stock_bp.route("/moves")
def moves():
    stmt, f = _moves_filtered()
    pagination = db.paginate(stmt, page=request.args.get("page", 1, type=int), per_page=40, error_out=False)
    item = db.session.get(Item, f["item"]) if f["item"] else None
    return render_template("erp/stock/moves.html", pagination=pagination, moves=pagination.items, f=f,
                           args=page_args(), warehouses=db.session.scalars(db.select(Warehouse).order_by(Warehouse.name)).all(),
                           kinds=MOVE_LABELS, item=item)


@stock_bp.route("/moves/export.csv")
def moves_export():
    stmt, _ = _moves_filtered()
    rows = [[m.at.strftime("%Y-%m-%d %H:%M"), m.item.sku, m.item.name, m.warehouse.code, m.kind_label, m.quantity,
             m.item.unit, m.unit_cost, m.balance, m.ref_label or "", m.note or "", m.user.name if m.user else ""]
            for m in db.session.scalars(stmt.limit(50000))]
    return csv_response("stock-moves", ["When", "SKU", "Item", "Warehouse", "Type", "Quantity", "Unit", "Unit cost",
                                        "Balance after", "Reference", "Note", "By"], rows)


# --------------------------------------------------------------------------- reservations (from the order page)

def reserve_form_for(order):
    form = ReserveForm(prefix="rsv")
    items = db.session.scalars(db.select(Item).where(Item.is_active.is_(True)).order_by(Item.sku)).all()
    form.item_id.choices = [(i.id, f"{i.sku} · {i.name}{' · ' + i.variant if i.variant else ''} ({i.available:g} {i.unit} free)")
                            for i in items]
    form.warehouse_id.choices = [(w.id, f"{w.code} · {w.name}") for w in active_warehouses()]
    return form


@stock_bp.route("/reserve/<int:oid>", methods=["POST"])
def reserve_for_order(oid):
    order = get_or_404(Order, oid)
    back = url_for("orders.view", oid=order.id) + "#materials"
    form = reserve_form_for(order)
    if not form.validate_on_submit():
        flash("Pick an item and enter a quantity above zero.", "error")
        return redirect(back)
    item = get_or_404(Item, form.item_id.data)
    try:
        r = reserve(order, item, form.warehouse_id.data, form.amount.data, current_user, form.note.data)
    except StockError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(back)
    from ...sales.services import log
    log(order, f"Reserved {r.quantity:g} {item.unit} {item.sku} from {r.warehouse.code}", "note", None, current_user)
    db.session.commit()
    flash(f"Reserved {r.quantity:g} {item.unit} of {item.sku} for {order.number}.", "success")
    return redirect(back)


@stock_bp.route("/reservations/<int:rid>/issue", methods=["POST"])
def issue_reservation(rid):
    r = get_or_404(Reservation, rid)
    back = url_for("orders.view", oid=r.order_id) + "#materials"
    try:
        got = issue(r, current_user)
    except StockError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(back)
    from ...sales.services import log
    log(r.order, f"Issued {got:g} {r.item.unit} {r.item.sku} to production", "note", None, current_user)
    db.session.commit()
    flash(f"Issued {got:g} {r.item.unit} of {r.item.sku}.", "success")
    return redirect(back)


@stock_bp.route("/reservations/<int:rid>/release", methods=["POST"])
def release_reservation(rid):
    r = get_or_404(Reservation, rid)
    back = url_for("orders.view", oid=r.order_id) + "#materials"
    left = release(r)
    from ...sales.services import log
    log(r.order, f"Released reservation of {left:g} {r.item.unit} {r.item.sku}", "note", None, current_user)
    db.session.commit()
    flash(f"Released {left:g} {r.item.unit} of {r.item.sku}.", "success")
    return redirect(back)


@stock_bp.route("/reservations")
def reservations():
    rows = db.session.scalars(db.select(Reservation).where(Reservation.status == "active")
                              .order_by(Reservation.created_at.desc())).all()
    return render_template("erp/stock/reservations.html", reservations=rows)
