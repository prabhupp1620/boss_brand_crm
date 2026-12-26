"""Stock posting, reservations, receiving and bills.

Every stock change goes through `post_move()`: it locks the item's balance
row, refuses to go below zero (except a counted "set to" adjustment), writes
the ledger line and keeps the moving-average cost on receipts.
"""
from datetime import date
from decimal import Decimal

from ..calling.services import now
from ..extensions import db
from ..sales.models import money
from .models import (
    PO_OPEN, Bill, Item, PurchaseLine, PurchaseOrder, Receipt, ReceiptLine, Reservation, StockLevel, StockMove,
    Warehouse, due_from, qty,
)


class StockError(ValueError):
    pass


def default_warehouse():
    wh = db.session.scalar(db.select(Warehouse).where(Warehouse.is_active.is_(True))
                           .order_by(Warehouse.is_default.desc(), Warehouse.id).limit(1))
    return wh


def active_warehouses():
    return db.session.scalars(db.select(Warehouse).where(Warehouse.is_active.is_(True))
                              .order_by(Warehouse.is_default.desc(), Warehouse.name)).all()


def _level(item_id, warehouse_id, lock=True) -> StockLevel:
    stmt = db.select(StockLevel).filter_by(item_id=item_id, warehouse_id=warehouse_id)
    if lock:
        stmt = stmt.with_for_update()
    level = db.session.scalar(stmt)
    if level is None:
        level = StockLevel(item_id=item_id, warehouse_id=warehouse_id, on_hand=0, reserved=0)
        db.session.add(level)
        db.session.flush()
        loaded = db.session.identity_map.get(db.inspect(Item).identity_key_from_primary_key((item_id,)))
        if loaded is not None:  # its .levels list was read before this row existed
            db.session.expire(loaded, ["levels"])
    return level


def post_move(item, warehouse_id, quantity, kind, user=None, unit_cost=None, ref_type="manual", ref_id=None,
              ref_label=None, note=None, allow_reserved=False) -> StockMove:
    """Add (+) or remove (-) stock and write the ledger line."""
    quantity = qty(quantity)
    if quantity == 0:
        raise StockError("Quantity can't be zero.")
    level = _level(item.id, warehouse_id)
    new_on_hand = qty(level.on_hand) + quantity
    if new_on_hand < 0:
        raise StockError(f"Only {qty(level.on_hand):g} {item.unit} of {item.sku} in stock there.")
    if quantity < 0 and not allow_reserved and new_on_hand < qty(level.reserved):
        raise StockError(f"{item.sku}: {qty(level.reserved):g} {item.unit} of the stock there is reserved for orders. "
                         f"Release a reservation first, or take less.")
    if kind in ("receipt", "opening") and quantity > 0 and unit_cost is not None:
        total_before = item.on_hand  # across warehouses, before this move
        cost = money(unit_cost)
        if total_before <= 0 or money(item.avg_cost) == 0:
            item.avg_cost = cost
        else:
            item.avg_cost = money((total_before * money(item.avg_cost) + quantity * cost) / (total_before + quantity))
        item.last_cost = cost
    level.on_hand = new_on_hand
    move = StockMove(item_id=item.id, warehouse_id=warehouse_id, at=now(), kind=kind, quantity=quantity,
                     unit_cost=money(unit_cost) if unit_cost is not None else money(item.avg_cost),
                     balance=new_on_hand, ref_type=ref_type, ref_id=ref_id, ref_label=(ref_label or "")[:60] or None,
                     note=(note or "")[:255] or None, user_id=user.id if user else None)
    db.session.add(move)
    db.session.flush()
    return move


def adjust(item, warehouse_id, mode, amount, user, note):
    """mode: add | remove | set (a physical count)."""
    amount = qty(amount)
    level = _level(item.id, warehouse_id)
    if mode == "set":
        change = amount - qty(level.on_hand)
        if change == 0:
            raise StockError("The count matches the stock already recorded — nothing to adjust.")
        return post_move(item, warehouse_id, change, "adjust", user, note=note or f"Counted {amount:g}")
    if amount <= 0:
        raise StockError("Enter a quantity above zero.")
    return post_move(item, warehouse_id, amount if mode == "add" else -amount, "adjust", user, note=note)


def transfer(item, from_id, to_id, amount, user, note=None):
    if from_id == to_id:
        raise StockError("Pick two different warehouses.")
    amount = qty(amount)
    if amount <= 0:
        raise StockError("Enter a quantity above zero.")
    src, dst = db.session.get(Warehouse, from_id), db.session.get(Warehouse, to_id)
    out = post_move(item, from_id, -amount, "transfer", user, ref_type="transfer", ref_label=f"To {dst.code}", note=note)
    post_move(item, to_id, amount, "transfer", user, unit_cost=None, ref_type="transfer",
              ref_id=out.id, ref_label=f"From {src.code}", note=note)
    out.ref_id = out.id
    return out


# --------------------------------------------------------------------------- reservations

def reserve(order, item, warehouse_id, amount, user, note=None) -> Reservation:
    amount = qty(amount)
    if amount <= 0:
        raise StockError("Enter a quantity above zero.")
    if order.status in ("dispatched", "delivered", "cancelled"):
        raise StockError(f"Order {order.number} is {order.status} — nothing left to reserve for.")
    level = _level(item.id, warehouse_id)
    if amount > level.available:
        raise StockError(f"Only {level.available:g} {item.unit} of {item.sku} is free in that warehouse.")
    level.reserved = qty(level.reserved) + amount
    r = Reservation(order_id=order.id, item_id=item.id, warehouse_id=warehouse_id, quantity=amount, issued=0,
                    status="active", note=(note or "")[:255] or None, user_id=user.id if user else None)
    db.session.add(r)
    db.session.flush()
    return r


def issue(reservation, user, amount=None):
    """Take reserved stock out (to production / dispatch). Defaults to everything outstanding."""
    if reservation.status != "active":
        raise StockError("That reservation is already closed.")
    amount = reservation.outstanding if amount is None else min(qty(amount), reservation.outstanding)
    if amount <= 0:
        raise StockError("Nothing left to issue.")
    level = _level(reservation.item_id, reservation.warehouse_id)
    level.reserved = max(qty(level.reserved) - amount, Decimal(0))
    post_move(reservation.item, reservation.warehouse_id, -amount, "issue", user, ref_type="order",
              ref_id=reservation.order_id, ref_label=reservation.order.number, allow_reserved=True)
    reservation.issued = qty(reservation.issued) + amount
    if reservation.outstanding <= 0:
        reservation.status = "issued"
    return amount


def release(reservation):
    if reservation.status != "active":
        return Decimal(0)
    left = reservation.outstanding
    level = _level(reservation.item_id, reservation.warehouse_id)
    level.reserved = max(qty(level.reserved) - left, Decimal(0))
    reservation.status = "released" if qty(reservation.issued) == 0 else "issued"
    return left


def on_order_status(order, status, user):
    """Called by sales.set_status: dispatch issues what is reserved, cancel releases it.

    Returns a short note for the order timeline, or None.
    """
    active = [r for r in getattr(order, "reservations", []) if r.status == "active"]
    if not active:
        return None
    if status == "dispatched":
        lines = []
        for r in active:
            got = issue(r, user)
            lines.append(f"{got:g} {r.item.unit} {r.item.sku}")
        return "Stock issued: " + ", ".join(lines)
    if status == "cancelled":
        for r in active:
            release(r)
        return f"{len(active)} stock reservation{'s' if len(active) != 1 else ''} released"
    return None


# --------------------------------------------------------------------------- numbering

def next_number(model, prefix: str) -> str:
    stem = f"{prefix}-{now().year}-"
    last = db.session.scalar(db.select(model.number).where(model.number.like(stem + "%"))
                             .order_by(model.id.desc()).limit(1))
    seq = 1
    if last:
        try:
            seq = int(last.rsplit("-", 1)[1]) + 1
        except ValueError:
            seq = (db.session.scalar(db.select(db.func.count(model.id)).where(model.number.like(stem + "%"))) or 0) + 1
    while db.session.scalar(db.select(model.id).filter_by(number=f"{stem}{seq:04d}")):
        seq += 1
    return f"{stem}{seq:04d}"


# --------------------------------------------------------------------------- receiving

def refresh_po_status(po):
    if po.status in ("cancelled", "closed", "draft"):
        return
    stock_lines = po.lines
    if stock_lines and all(qty(l.received) >= qty(l.quantity) for l in stock_lines):
        po.status = "received"
    elif any(qty(l.received) > 0 for l in stock_lines):
        po.status = "partial"
    else:
        po.status = "sent"


def receive(po, rows, received_on, warehouse_id, user, supplier_invoice_no=None, note=None) -> Receipt:
    """rows: [(PurchaseLine, accepted_qty, rejected_qty)]. Creates the GRN and posts stock."""
    if po.status not in PO_OPEN:
        raise StockError("Only a sent or part-received PO can be received against. Mark it sent first.")
    rows = [(l, qty(a), qty(r)) for l, a, r in rows if qty(a) > 0 or qty(r) > 0]
    if not rows:
        raise StockError("Enter the quantity received on at least one line.")
    for line, accepted, rejected in rows:
        if accepted < 0 or rejected < 0:
            raise StockError("Quantities can't be negative.")
        if accepted > line.pending * Decimal("1.10") + Decimal("0.001"):
            raise StockError(f"{line.description}: {accepted:g} received but only {line.pending:g} pending "
                             f"(up to 10% over is allowed).")
    grn = Receipt(number=next_number(Receipt, "GRN"), po_id=po.id, supplier_id=po.supplier_id,
                  warehouse_id=warehouse_id, received_on=received_on,
                  supplier_invoice_no=(supplier_invoice_no or "").strip()[:60] or None,
                  note=(note or "").strip()[:255] or None, created_by_id=user.id if user else None)
    db.session.add(grn)
    db.session.flush()
    for line, accepted, rejected in rows:
        grn.lines.append(ReceiptLine(po_line_id=line.id, item_id=line.item_id, quantity=accepted, rejected=rejected,
                                     unit_cost=money(line.unit_price)))
        line.received = qty(line.received) + accepted
        if line.item and accepted > 0:
            post_move(line.item, warehouse_id, accepted, "receipt", user, unit_cost=line.unit_price,
                      ref_type="grn", ref_id=grn.id, ref_label=f"{grn.number} · {po.number}")
    refresh_po_status(po)
    db.session.flush()
    return grn


def bill_from_receipt(grn, bill_no, bill_date, user, other_charges=0, notes=None) -> Bill:
    if grn.bill:
        raise StockError(f"{grn.number} is already billed ({grn.bill.bill_no}).")
    supplier = grn.supplier
    clash = db.session.scalar(db.select(Bill).filter_by(supplier_id=supplier.id, bill_no=bill_no.strip()))
    if clash:
        raise StockError(f"Bill {bill_no} from {supplier.name} is already recorded.")
    bill = Bill(supplier_id=supplier.id, po_id=grn.po_id, receipt_id=grn.id, bill_no=bill_no.strip()[:60],
                bill_date=bill_date, due_date=due_from(bill_date, supplier), taxable=grn.value, tax=grn.tax,
                other_charges=money(other_charges), notes=(notes or "").strip()[:255] or None,
                created_by_id=user.id if user else None)
    bill.recalculate()
    db.session.add(bill)
    db.session.flush()
    return bill


# --------------------------------------------------------------------------- reporting

def low_stock_items(limit=None):
    items = db.session.scalars(db.select(Item).where(Item.is_active.is_(True), Item.reorder_level > 0)
                               .order_by(Item.sku)).all()
    low = [i for i in items if i.is_low]
    return low[:limit] if limit else low


def low_stock_count() -> int:
    return len(low_stock_items())


def stock_value() -> Decimal:
    row = db.session.execute(
        db.select(db.func.coalesce(db.func.sum(StockLevel.on_hand * Item.avg_cost), 0))
        .join(Item, StockLevel.item_id == Item.id)).scalar()
    return money(row)


def payables():
    """Unpaid bills: (total due, overdue amount, ageing buckets)."""
    bills = db.session.scalars(db.select(Bill).where(Bill.paid < Bill.total)).all()
    buckets = {"current": Decimal(0), "1-30": Decimal(0), "31-60": Decimal(0), "60+": Decimal(0)}
    for b in bills:
        d = b.days_overdue
        key = "current" if d == 0 else ("1-30" if d <= 30 else ("31-60" if d <= 60 else "60+"))
        buckets[key] += b.balance
    due = sum(buckets.values(), Decimal(0))
    return {"due": money(due), "overdue": money(due - buckets["current"]), "buckets": buckets, "count": len(bills)}


def supplier_balance(supplier_id) -> Decimal:
    row = db.session.execute(db.select(db.func.coalesce(db.func.sum(Bill.total - Bill.paid), 0))
                             .where(Bill.supplier_id == supplier_id)).scalar()
    return money(row)


def open_po_value() -> Decimal:
    """Value of what is still to arrive on sent / part-received POs (excl. GST)."""
    total = Decimal(0)
    for line in db.session.scalars(db.select(PurchaseLine).join(PurchaseOrder)
                                   .where(PurchaseOrder.status.in_(PO_OPEN))):
        total += money(line.pending * money(line.unit_price))
    return money(total)


def today() -> date:
    return now().date()
