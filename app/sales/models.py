"""Companies, orders and CRM settings. Tables are prefixed `crm_`.

Customers (people, `call_customers`) belong to a company through
`call_customers.company_id`. An order belongs to a company and a contact, and
optionally to the website quote request it was converted from.
"""
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from ..extensions import db

COMPANY_STATUSES = ("prospect", "active", "inactive")
ORDER_STATUSES = ("confirmed", "in-production", "ready", "dispatched", "delivered", "cancelled")
ORDER_FLOW = ORDER_STATUSES[:-1]
OPEN_ORDER_STATUSES = ("confirmed", "in-production", "ready", "dispatched")
PAYMENT_MODES = ("upi", "neft-rtgs", "imps", "cheque", "cash", "card", "other")
PAYMENT_MODE_LABELS = {"upi": "UPI", "neft-rtgs": "NEFT / RTGS", "imps": "IMPS", "cheque": "Cheque",
                       "cash": "Cash", "card": "Card", "other": "Other"}

TWO = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(value or 0).quantize(TWO, rounding=ROUND_HALF_UP)


def label(value) -> str:
    return (value or "").replace("-", " ").capitalize()


class AppSetting(db.Model):
    """CRM-only key/value settings (business + invoicing). Never exposed to the website."""

    __tablename__ = "crm_settings"

    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.Text)


class Company(db.Model):
    __tablename__ = "crm_companies"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    name_key = db.Column(db.String(200), unique=True, nullable=False)  # normalised, for de-duplication
    legal_name = db.Column(db.String(200))
    industry = db.Column(db.String(120))
    gstin = db.Column(db.String(15))
    pan = db.Column(db.String(10))
    website = db.Column(db.String(255))
    email = db.Column(db.String(254))
    phone = db.Column(db.String(20))
    address = db.Column(db.Text)
    city = db.Column(db.String(120))
    state = db.Column(db.String(80))
    pincode = db.Column(db.String(6))
    status = db.Column(db.String(12), nullable=False, default="prospect")
    source = db.Column(db.String(12), nullable=False, default="manual")  # manual | auto | demo
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), index=True)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    owner = db.relationship("User")
    contacts = db.relationship("Customer", backref="organisation", order_by="Customer.name")

    @property
    def initials(self) -> str:
        parts = [p for p in (self.name or "").split() if p[:1].isalnum()]
        return ((parts[0][0] + (parts[1][0] if len(parts) > 1 else "")) if parts else "#").upper()

    @property
    def location(self) -> str:
        return ", ".join(p for p in (self.city, self.state) if p)


class Order(db.Model):
    __tablename__ = "crm_orders"

    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(30), unique=True, nullable=False)
    company_id = db.Column(db.Integer, db.ForeignKey("crm_companies.id", ondelete="SET NULL"), index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("call_customers.id", ondelete="SET NULL"), index=True)
    # No DB-level FK to the website's tables: their ids are INT UNSIGNED in production
    # (hand-written DDL) but signed in the models, so a constraint can't match both.
    quote_request_id = db.Column(db.Integer, unique=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), index=True)

    status = db.Column(db.String(20), nullable=False, default="confirmed", index=True)
    order_date = db.Column(db.Date, nullable=False, index=True)
    due_date = db.Column(db.Date)
    dispatched_at = db.Column(db.DateTime)
    delivered_at = db.Column(db.DateTime)
    cancel_reason = db.Column(db.String(255))

    customer_po = db.Column(db.String(80))
    ship_name = db.Column(db.String(160))
    ship_phone = db.Column(db.String(20))
    ship_address = db.Column(db.Text)
    ship_city = db.Column(db.String(120))
    ship_state = db.Column(db.String(80))
    ship_pincode = db.Column(db.String(6))
    courier = db.Column(db.String(80))
    tracking_no = db.Column(db.String(80))

    discount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    shipping_charge = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    subtotal = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    tax_total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    paid = db.Column(db.Numeric(12, 2), nullable=False, default=0)

    notes = db.Column(db.Text)           # printed on the proforma
    internal_notes = db.Column(db.Text)  # team only
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    company = db.relationship("Company", backref=db.backref("orders", order_by="Order.order_date.desc()"))
    customer = db.relationship("Customer")
    quote = db.relationship("QuoteRequest", primaryjoin="foreign(Order.quote_request_id) == QuoteRequest.id")
    owner = db.relationship("User", foreign_keys=[owner_id])
    lines = db.relationship("OrderLine", backref="order", order_by="OrderLine.sort_order", cascade="all, delete-orphan")
    payments = db.relationship("Payment", backref="order", order_by="Payment.paid_on", cascade="all, delete-orphan")
    events = db.relationship("OrderEvent", backref="order", order_by="OrderEvent.id.desc()", cascade="all, delete-orphan")

    @property
    def balance(self) -> Decimal:
        return money(self.total) - money(self.paid) if self.status != "cancelled" else Decimal("0.00")

    @property
    def payment_status(self) -> str:
        if self.status == "cancelled":
            return "cancelled"
        if money(self.total) <= 0:
            return "n/a"
        if money(self.paid) >= money(self.total):
            return "paid"
        return "partial" if money(self.paid) > 0 else "unpaid"

    @property
    def units(self) -> int:
        return sum(line.quantity or 0 for line in self.lines)

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_ORDER_STATUSES

    @property
    def is_late(self) -> bool:
        return bool(self.due_date) and self.status in ("confirmed", "in-production", "ready") and \
            self.due_date < datetime.now().date()

    @property
    def status_label(self) -> str:
        return label(self.status)

    def recalculate(self):
        """Subtotal, order discount spread over lines before tax, GST per line, total."""
        subtotal = sum((money(l.quantity * money(l.unit_price)) for l in self.lines), Decimal("0.00"))
        discount = min(money(self.discount), subtotal)
        factor = (subtotal - discount) / subtotal if subtotal else Decimal(0)
        tax = sum((money(money(l.quantity * money(l.unit_price)) * factor * money(l.gst_rate) / 100) for l in self.lines),
                  Decimal("0.00"))
        self.subtotal, self.discount, self.tax_total = subtotal, discount, money(tax)
        self.total = money(subtotal - discount + tax + money(self.shipping_charge))
        self.paid = money(sum((money(p.amount) for p in self.payments), Decimal("0.00")))

    def tax_breakup(self, business_state):
        """[(rate, taxable, cgst, sgst, igst)] — intra-state splits into CGST+SGST, otherwise IGST."""
        subtotal = money(self.subtotal)
        factor = (subtotal - money(self.discount)) / subtotal if subtotal else Decimal(0)
        intra = bool(business_state and self.ship_state) and \
            business_state.strip().lower() == self.ship_state.strip().lower()
        rows = {}
        for l in self.lines:
            rate = money(l.gst_rate)
            rows[rate] = rows.get(rate, Decimal(0)) + money(l.quantity * money(l.unit_price)) * factor
        out = []
        for rate, taxable in sorted(rows.items()):
            tax = money(taxable * rate / 100)
            half = money(tax / 2)
            out.append((rate, money(taxable), half if intra else 0, (tax - half) if intra else 0, 0 if intra else tax))
        return out, intra


class OrderLine(db.Model):
    __tablename__ = "crm_order_lines"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("crm_orders.id", ondelete="CASCADE"), nullable=False)
    product_id = db.Column(db.Integer)  # products.id — no FK, see Order.quote_request_id
    description = db.Column(db.String(255), nullable=False)
    colour = db.Column(db.String(80))
    sizes = db.Column(db.String(255))     # "S×20, M×40, L×40"
    branding = db.Column(db.String(255))  # "Front chest embroidery"
    quantity = db.Column(db.Integer, nullable=False, default=0)
    unit_price = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    gst_rate = db.Column(db.Numeric(5, 2), nullable=False, default=5)
    sort_order = db.Column(db.Integer, nullable=False, default=0)

    product = db.relationship("Product", primaryjoin="foreign(OrderLine.product_id) == Product.id")

    @property
    def amount(self) -> Decimal:
        return money((self.quantity or 0) * money(self.unit_price))


class Payment(db.Model):
    __tablename__ = "crm_order_payments"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("crm_orders.id", ondelete="CASCADE"), nullable=False)
    paid_on = db.Column(db.Date, nullable=False, index=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    mode = db.Column(db.String(12), nullable=False, default="neft-rtgs")
    reference = db.Column(db.String(80))
    note = db.Column(db.String(255))
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    @property
    def mode_label(self) -> str:
        return PAYMENT_MODE_LABELS.get(self.mode, self.mode)


class OrderEvent(db.Model):
    """Status changes, payments and edits — the order's timeline."""

    __tablename__ = "crm_order_events"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("crm_orders.id", ondelete="CASCADE"), nullable=False)
    at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    kind = db.Column(db.String(12), nullable=False, default="status")  # status | payment | edit | note
    status = db.Column(db.String(20))
    text = db.Column(db.String(255))
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))

    user = db.relationship("User")
