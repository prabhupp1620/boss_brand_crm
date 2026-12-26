from flask import Blueprint, flash, redirect, render_template, url_for

from ...extensions import db
from ..forms import WarehouseForm
from ..models import Item, StockLevel, StockMove, Warehouse
from .common import get_or_404, need_manager, protect

warehouses_bp = Blueprint("erp_warehouses", __name__, url_prefix="/inventory/warehouses")
protect(warehouses_bp)


@warehouses_bp.route("/")
def index():
    whs = db.session.scalars(db.select(Warehouse).order_by(Warehouse.is_active.desc(), Warehouse.is_default.desc(),
                                                           Warehouse.name)).all()
    stats = {wid: (n, v) for wid, n, v in db.session.execute(
        db.select(StockLevel.warehouse_id, db.func.count(StockLevel.id),
                  db.func.coalesce(db.func.sum(StockLevel.on_hand * Item.avg_cost), 0))
        .join(Item, Item.id == StockLevel.item_id)
        .where(StockLevel.on_hand != 0).group_by(StockLevel.warehouse_id))}
    return render_template("erp/warehouses/index.html", warehouses=whs, stats=stats)


def _save(wh, form):
    wh.code = form.code.data.strip().upper()
    wh.name = form.name.data.strip()
    wh.address = (form.address.data or "").strip() or None
    wh.notes = (form.notes.data or "").strip() or None
    wh.is_active = form.is_active.data
    wh.is_default = form.is_default.data and wh.is_active
    db.session.flush()  # a new warehouse needs its id before the bulk update below
    if wh.is_default:
        db.session.execute(db.update(Warehouse).where(Warehouse.id != wh.id).values(is_default=False))
    elif not db.session.scalar(db.select(Warehouse.id).where(Warehouse.is_default.is_(True), Warehouse.id != wh.id)):
        wh.is_default = wh.is_active  # always keep one default


def _code_taken(code, wid=None):
    stmt = db.select(Warehouse.id).where(Warehouse.code == code.strip().upper())
    if wid:
        stmt = stmt.where(Warehouse.id != wid)
    return db.session.scalar(stmt) is not None


@warehouses_bp.route("/new", methods=["GET", "POST"])
def create():
    denied = need_manager(url_for("erp_warehouses.index"))
    if denied:
        return denied
    form = WarehouseForm()
    if form.validate_on_submit():
        if _code_taken(form.code.data):
            form.code.errors.append("That code is already used.")
        else:
            wh = Warehouse()
            db.session.add(wh)
            _save(wh, form)
            db.session.commit()
            flash(f"Warehouse {wh.code} added.", "success")
            return redirect(url_for("erp_warehouses.index"))
    return render_template("erp/warehouses/form.html", form=form, warehouse=None)


@warehouses_bp.route("/<int:wid>/edit", methods=["GET", "POST"])
def edit(wid):
    denied = need_manager(url_for("erp_warehouses.index"))
    if denied:
        return denied
    wh = get_or_404(Warehouse, wid)
    form = WarehouseForm(obj=wh)
    if form.validate_on_submit():
        if _code_taken(form.code.data, wh.id):
            form.code.errors.append("That code is already used.")
        elif not form.is_active.data and db.session.scalar(
                db.select(StockLevel.id).where(StockLevel.warehouse_id == wh.id, StockLevel.on_hand != 0).limit(1)):
            form.is_active.errors.append("This warehouse still holds stock. Transfer it out first.")
        else:
            _save(wh, form)
            db.session.commit()
            flash(f"Warehouse {wh.code} saved.", "success")
            return redirect(url_for("erp_warehouses.index"))
    return render_template("erp/warehouses/form.html", form=form, warehouse=wh)


@warehouses_bp.route("/<int:wid>/delete", methods=["POST"])
def delete(wid):
    denied = need_manager(url_for("erp_warehouses.index"))
    if denied:
        return denied
    wh = get_or_404(Warehouse, wid)
    if db.session.scalar(db.select(StockMove.id).filter_by(warehouse_id=wh.id).limit(1)):
        flash("This warehouse has stock history. Mark it inactive instead.", "error")
        return redirect(url_for("erp_warehouses.index"))
    code = wh.code
    db.session.delete(wh)
    db.session.commit()
    flash(f"Warehouse {code} deleted.", "success")
    return redirect(url_for("erp_warehouses.index"))
