"""Inventory (`inv_*`) and purchasing (`pur_*`).

Stock is a ledger: every change is a `StockMove`, and `StockLevel` holds the
running balance per item per warehouse so lists don't have to sum the ledger.
Both are only ever written through `services.post_move()`, which keeps them in
step and refuses to take stock below zero.

Reservations earmark stock for a sales order (`crm_orders`) without moving it:
`available = on_hand - reserved`. Dispatching the order issues what was
reserved; cancelling it releases the earmark.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

from ..extensions import db
from ..sales.models import PAYMENT_MODE_LABELS, label, money

ITEM_KINDS = ("blank", "fabric", "trim", "packaging", "consumable", "finished")
ITEM_KIND_LABELS = {"blank": "Blank garment", "fabric": "Fabric", "trim": "Trims & accessories",
                    "packaging": "Packaging", "consumable": "Consumable", "finished": "Finished goods"}
UNITS = ("pcs", "m", "kg", "roll", "box", "set", "pack")
MOVE_KINDS = ("opening", "receipt", "issue", "adjust", "transfer")
MOVE_LABELS = {"opening": "Opening stock", "receipt": "Goods receipt", "issue": "Issued",
               "adjust": "Adjustment", "transfer": "Transfer"}

PO_STATUSES = ("draft", "sent", "partial", "received", "closed", "cancelled")
PO_OPEN = ("sent", "partial")
SUPPLIER_CATEGORIES = ("blanks", "fabric", "trims", "printing", "embroidery", "packaging", "logistics", "other")

Q3 = Decimal("0.001")


def qty(value) -> Decimal:
    return Decimal(value or 0).quantize(Q3)


# --------------------------------------------------------------------------- inventory

class Warehouse(db.Model):
    __tablename__ = "inv_warehouses"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(12), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    address = db.Column(db.Text)
    is_default = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    notes = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)


class Item(db.Model):
    __tablename__ = "inv_items"

    id = db.Column(db.Integer, primary_key=True)
    sku = db.Column(db.String(60), unique=True, nullable=False)
    name = db.Column(db.String(200), nullable=False)
    kind = db.Column(db.String(20), nullable=False, default="blank", index=True)
    unit = db.Column(db.String(10), nullable=False, default="pcs")
    product_id = db.Column(db.Integer)  # website products.id — no FK, its ids are unsigned in production
    colour = db.Column(db.String(80))
    size = db.Column(db.String(20))
    hsn = db.Column(db.String(10))
    gst_rate = db.Column(db.Numeric(5, 2), nullable=False, default=5)
    reorder_level = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    reorder_qty = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    avg_cost = db.Column(db.Numeric(12, 2), nullable=False, default=0)   # moving average, excl. GST
    last_cost = db.Column(db.Numeric(12, 2))
    supplier_id = db.Column(db.Integer, db.ForeignKey("pur_suppliers.id", ondelete="SET NULL"), index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    supplier = db.relationship("Supplier")
    product = db.relationship("Product", primaryjoin="foreign(Item.product_id) == Product.id")
    levels = db.relationship("StockLevel", backref="item", cascade="all, delete-orphan")

    @property
    def kind_label(self):
        return ITEM_KIND_LABELS.get(self.kind, label(self.kind))

    @property
    def variant(self):
        return " · ".join(p for p in (self.colour, self.size) if p)

    @property
    def on_hand(self) -> Decimal:
        return qty(sum((qty(l.on_hand) for l in self.levels), Decimal(0)))

    @property
    def reserved(self) -> Decimal:
        return qty(sum((qty(l.reserved) for l in self.levels), Decimal(0)))

    @property
    def available(self) -> Decimal:
        return self.on_hand - self.reserved

    @property
    def stock_value(self) -> Decimal:
        return money(self.on_hand * money(self.avg_cost))

    @property
    def is_low(self) -> bool:
        return self.is_active and qty(self.reorder_level) > 0 and self.available <= qty(self.reorder_level)


class StockLevel(db.Model):
    __tablename__ = "inv_stock"
    __table_args__ = (db.UniqueConstraint("item_id", "warehouse_id", name="uq_inv_stock_item_wh"),)

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("inv_items.id", ondelete="CASCADE"), nullable=False)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("inv_warehouses.id", ondelete="CASCADE"), nullable=False, index=True)
    on_hand = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    reserved = db.Column(db.Numeric(14, 3), nullable=False, default=0)

    warehouse = db.relationship("Warehouse")

    @property
    def available(self) -> Decimal:
        return qty(self.on_hand) - qty(self.reserved)


class StockMove(db.Model):
    __tablename__ = "inv_moves"

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("inv_items.id", ondelete="RESTRICT"), nullable=False, index=True)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("inv_warehouses.id", ondelete="RESTRICT"), nullable=False, index=True)
    at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    kind = db.Column(db.String(12), nullable=False)
    quantity = db.Column(db.Numeric(14, 3), nullable=False)        # signed: + in, - out
    unit_cost = db.Column(db.Numeric(12, 2))
    balance = db.Column(db.Numeric(14, 3), nullable=False)          # on hand in this warehouse after the move
    ref_type = db.Column(db.String(12))                             # grn | order | transfer | manual
    ref_id = db.Column(db.Integer)
    ref_label = db.Column(db.String(60))
    note = db.Column(db.String(255))
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))

    item = db.relationship("Item")
    warehouse = db.relationship("Warehouse")
    user = db.relationship("User")

    @property
    def kind_label(self):
        return MOVE_LABELS.get(self.kind, label(self.kind))


class Reservation(db.Model):
    """Stock earmarked for a sales order."""

    __tablename__ = "inv_reservations"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("crm_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    item_id = db.Column(db.Integer, db.ForeignKey("inv_items.id", ondelete="RESTRICT"), nullable=False, index=True)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("inv_warehouses.id", ondelete="RESTRICT"), nullable=False)
    quantity = db.Column(db.Numeric(14, 3), nullable=False)
    issued = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    status = db.Column(db.String(10), nullable=False, default="active", index=True)  # active | issued | released
    note = db.Column(db.String(255))
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    order = db.relationship("Order", backref=db.backref("reservations", order_by="Reservation.id",
                                                         cascade="all, delete-orphan"))
    item = db.relationship("Item")
    warehouse = db.relationship("Warehouse")

    @property
    def outstanding(self) -> Decimal:
        return qty(self.quantity) - qty(self.issued) if self.status == "active" else Decimal(0)


# --------------------------------------------------------------------------- purchasing

class Supplier(db.Model):
    __tablename__ = "pur_suppliers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    category = db.Column(db.String(20), nullable=False, default="other")
    contact_person = db.Column(db.String(120))
    phone = db.Column(db.String(20))
    email = db.Column(db.String(254))
    gstin = db.Column(db.String(15))
    pan = db.Column(db.String(10))
    address = db.Column(db.Text)
    city = db.Column(db.String(120))
    state = db.Column(db.String(80))
    pincode = db.Column(db.String(6))
    payment_terms_days = db.Column(db.Integer, nullable=False, default=30)
    bank_name = db.Column(db.String(120))
    bank_account = db.Column(db.String(30))
    bank_ifsc = db.Column(db.String(11))
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    @property
    def initials(self) -> str:
        parts = [p for p in (self.name or "").split() if p[:1].isalnum()]
        return ((parts[0][0] + (parts[1][0] if len(parts) > 1 else "")) if parts else "#").upper()

    @property
    def location(self) -> str:
        return ", ".join(p for p in (self.city, self.state) if p)


class PurchaseOrder(db.Model):
    __tablename__ = "pur_orders"

    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(30), unique=True, nullable=False)
    supplier_id = db.Column(db.Integer, db.ForeignKey("pur_suppliers.id", ondelete="RESTRICT"), nullable=False, index=True)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("inv_warehouses.id", ondelete="RESTRICT"), nullable=False)
    sales_order_id = db.Column(db.Integer, db.ForeignKey("crm_orders.id", ondelete="SET NULL"), index=True)
    status = db.Column(db.String(12), nullable=False, default="draft", index=True)
    order_date = db.Column(db.Date, nullable=False, index=True)
    expected_date = db.Column(db.Date)
    sent_at = db.Column(db.DateTime)
    subtotal = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    tax_total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    shipping_charge = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    notes = db.Column(db.Text)            # printed on the PO
    internal_notes = db.Column(db.Text)
    cancel_reason = db.Column(db.String(255))
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    supplier = db.relationship("Supplier", backref=db.backref("purchase_orders", order_by="PurchaseOrder.order_date.desc()"))
    warehouse = db.relationship("Warehouse")
    sales_order = db.relationship("Order")
    created_by = db.relationship("User")
    lines = db.relationship("PurchaseLine", backref="po", order_by="PurchaseLine.sort_order",
                            cascade="all, delete-orphan")
    receipts = db.relationship("Receipt", backref="po", order_by="Receipt.id")

    @property
    def status_label(self):
        return {"partial": "Part received"}.get(self.status, label(self.status))

    @property
    def is_late(self) -> bool:
        return bool(self.expected_date) and self.status in PO_OPEN and self.expected_date < date.today()

    @property
    def editable(self) -> bool:
        return self.status in ("draft", "sent") and not self.receipts

    @property
    def received_pct(self) -> int:
        ordered = sum((qty(l.quantity) for l in self.lines), Decimal(0))
        got = sum((min(qty(l.received), qty(l.quantity)) for l in self.lines), Decimal(0))
        return int(got * 100 / ordered) if ordered else 0

    def recalculate(self):
        self.subtotal = money(sum((l.amount for l in self.lines), Decimal(0)))
        self.tax_total = money(sum((money(l.amount * money(l.gst_rate) / 100) for l in self.lines), Decimal(0)))
        self.total = money(self.subtotal + self.tax_total + money(self.shipping_charge))

    def tax_breakup(self, business_state):
        intra = bool(business_state and self.supplier and self.supplier.state) and \
            business_state.strip().lower() == self.supplier.state.strip().lower()
        rows = {}
        for l in self.lines:
            rows[money(l.gst_rate)] = rows.get(money(l.gst_rate), Decimal(0)) + l.amount
        out = []
        for rate, taxable in sorted(rows.items()):
            tax = money(taxable * rate / 100)
            half = money(tax / 2)
            out.append((rate, money(taxable), half if intra else 0, (tax - half) if intra else 0, 0 if intra else tax))
        return out, intra


class PurchaseLine(db.Model):
    __tablename__ = "pur_order_lines"

    id = db.Column(db.Integer, primary_key=True)
    po_id = db.Column(db.Integer, db.ForeignKey("pur_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    # Empty for a service line (printing, embroidery job work, freight) that adds no stock.
    item_id = db.Column(db.Integer, db.ForeignKey("inv_items.id", ondelete="RESTRICT"), index=True)
    description = db.Column(db.String(255), nullable=False)
    quantity = db.Column(db.Numeric(14, 3), nullable=False)
    received = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    unit_price = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    gst_rate = db.Column(db.Numeric(5, 2), nullable=False, default=5)
    sort_order = db.Column(db.Integer, nullable=False, default=0)

    item = db.relationship("Item")

    @property
    def amount(self) -> Decimal:
        return money(qty(self.quantity) * money(self.unit_price))

    @property
    def pending(self) -> Decimal:
        return max(qty(self.quantity) - qty(self.received), Decimal(0))

    @property
    def unit(self):
        return self.item.unit if self.item else ""


class Receipt(db.Model):
    """Goods receipt note (GRN): what actually arrived against a PO."""

    __tablename__ = "pur_receipts"

    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(30), unique=True, nullable=False)
    po_id = db.Column(db.Integer, db.ForeignKey("pur_orders.id", ondelete="RESTRICT"), nullable=False, index=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey("pur_suppliers.id", ondelete="RESTRICT"), nullable=False, index=True)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("inv_warehouses.id", ondelete="RESTRICT"), nullable=False)
    received_on = db.Column(db.Date, nullable=False, index=True)
    supplier_invoice_no = db.Column(db.String(60))
    note = db.Column(db.String(255))
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    supplier = db.relationship("Supplier")
    warehouse = db.relationship("Warehouse")
    created_by = db.relationship("User")
    lines = db.relationship("ReceiptLine", backref="receipt", cascade="all, delete-orphan", order_by="ReceiptLine.id")

    @property
    def value(self) -> Decimal:
        return money(sum((l.amount for l in self.lines), Decimal(0)))

    @property
    def tax(self) -> Decimal:
        return money(sum((money(l.amount * money(l.po_line.gst_rate) / 100) for l in self.lines), Decimal(0)))


class ReceiptLine(db.Model):
    __tablename__ = "pur_receipt_lines"

    id = db.Column(db.Integer, primary_key=True)
    receipt_id = db.Column(db.Integer, db.ForeignKey("pur_receipts.id", ondelete="CASCADE"), nullable=False, index=True)
    po_line_id = db.Column(db.Integer, db.ForeignKey("pur_order_lines.id", ondelete="RESTRICT"), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey("inv_items.id", ondelete="RESTRICT"))
    quantity = db.Column(db.Numeric(14, 3), nullable=False, default=0)   # accepted into stock
    rejected = db.Column(db.Numeric(14, 3), nullable=False, default=0)   # sent back, not counted as received
    unit_cost = db.Column(db.Numeric(12, 2), nullable=False, default=0)

    po_line = db.relationship("PurchaseLine")
    item = db.relationship("Item")

    @property
    def amount(self) -> Decimal:
        return money(qty(self.quantity) * money(self.unit_cost))


class Bill(db.Model):
    """A supplier's invoice, to be paid."""

    __tablename__ = "pur_bills"
    __table_args__ = (db.UniqueConstraint("supplier_id", "bill_no", name="uq_pur_bill_supplier_no"),)

    id = db.Column(db.Integer, primary_key=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey("pur_suppliers.id", ondelete="RESTRICT"), nullable=False, index=True)
    po_id = db.Column(db.Integer, db.ForeignKey("pur_orders.id", ondelete="SET NULL"), index=True)
    receipt_id = db.Column(db.Integer, db.ForeignKey("pur_receipts.id", ondelete="SET NULL"), unique=True)
    bill_no = db.Column(db.String(60), nullable=False)
    bill_date = db.Column(db.Date, nullable=False, index=True)
    due_date = db.Column(db.Date, index=True)
    taxable = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    tax = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    other_charges = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    paid = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    notes = db.Column(db.String(255))
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    supplier = db.relationship("Supplier", backref=db.backref("bills", order_by="Bill.bill_date.desc()"))
    po = db.relationship("PurchaseOrder", backref="bills")
    receipt = db.relationship("Receipt", backref=db.backref("bill", uselist=False))
    payments = db.relationship("BillPayment", backref="bill", order_by="BillPayment.paid_on",
                               cascade="all, delete-orphan")

    @property
    def balance(self) -> Decimal:
        return money(self.total) - money(self.paid)

    @property
    def status(self) -> str:
        if money(self.paid) >= money(self.total):
            return "paid"
        return "partial" if money(self.paid) > 0 else "unpaid"

    @property
    def is_overdue(self) -> bool:
        return self.balance > 0 and bool(self.due_date) and self.due_date < date.today()

    @property
    def days_overdue(self) -> int:
        return (date.today() - self.due_date).days if self.is_overdue else 0

    def recalculate(self):
        self.total = money(money(self.taxable) + money(self.tax) + money(self.other_charges))
        self.paid = money(sum((money(p.amount) for p in self.payments), Decimal(0)))


class BillPayment(db.Model):
    __tablename__ = "pur_bill_payments"

    id = db.Column(db.Integer, primary_key=True)
    bill_id = db.Column(db.Integer, db.ForeignKey("pur_bills.id", ondelete="CASCADE"), nullable=False, index=True)
    paid_on = db.Column(db.Date, nullable=False, index=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    mode = db.Column(db.String(12), nullable=False, default="neft-rtgs")
    reference = db.Column(db.String(80))
    note = db.Column(db.String(255))
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    @property
    def mode_label(self):
        return PAYMENT_MODE_LABELS.get(self.mode, self.mode)


def due_from(bill_date: date, supplier) -> date:
    return bill_date + timedelta(days=int(supplier.payment_terms_days or 0)) if supplier else bill_date
