"""Companies (auto-built from customers), order numbering/totals, quote → order, analytics."""
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from urllib.parse import urlparse

from ..calling.models import CallLog, Customer, CustomerSource
from ..calling.services import now
from ..extensions import db
from ..models import ContactRequest, Product, QuoteRequest, User
from .models import Company, Order, OrderEvent, OrderLine, Payment, money
from .settings_store import business

_SUFFIXES = r"\b(private|pvt|limited|ltd|llp|inc|co|company|corp|corporation|opc|the)\b"


def company_key(name) -> str:
    """'Acme Textiles Pvt. Ltd.' and 'ACME TEXTILES' -> 'acme textiles'."""
    text = re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower().replace("&", " and "))
    text = re.sub(_SUFFIXES, " ", text)
    return re.sub(r"\s+", " ", text).strip()[:200]


def find_or_create_company(name, source="auto", **fields):
    key = company_key(name)
    if not key or key in ("na", "n a", "none", "individual", "self", "personal", "test"):
        return None
    company = db.session.scalar(db.select(Company).filter_by(name_key=key))
    if company is None:
        company = Company(name=name.strip()[:200], name_key=key, source=source, status="prospect")
        db.session.add(company)
    for attr, value in fields.items():
        if value and not getattr(company, attr):
            setattr(company, attr, value)
    db.session.flush()
    return company


def sync_companies() -> int:
    """Give every customer with a company name a company record. Returns new links made."""
    linked = 0
    for c in db.session.scalars(db.select(Customer).where(Customer.company_id.is_(None), Customer.company.isnot(None))):
        company = find_or_create_company(c.company, city=c.city, state=c.state)
        if company:
            c.company_id = company.id
            if company.owner_id is None and c.owner_id:
                company.owner_id = c.owner_id
            linked += 1
    if linked:
        db.session.commit()
    return linked


def company_stats(company_ids=None):
    """{company_id: {contacts, orders, revenue, balance, last_order}} for the list page."""
    stmt = db.select(Order.company_id, db.func.count(Order.id), db.func.sum(Order.total), db.func.sum(Order.paid),
                     db.func.max(Order.order_date)).where(Order.status != "cancelled").group_by(Order.company_id)
    contacts = db.select(Customer.company_id, db.func.count(Customer.id)).group_by(Customer.company_id)
    if company_ids is not None:
        stmt = stmt.where(Order.company_id.in_(company_ids))
        contacts = contacts.where(Customer.company_id.in_(company_ids))
    out = {}
    for cid, n, total, paid, last in db.session.execute(stmt):
        out[cid] = {"orders": n, "revenue": money(total), "balance": money(total) - money(paid), "last_order": last}
    for cid, n in db.session.execute(contacts):
        out.setdefault(cid, {"orders": 0, "revenue": Decimal(0), "balance": Decimal(0), "last_order": None})["contacts"] = n
    return out


# --------------------------------------------------------------------------- orders

def next_order_number() -> str:
    prefix = (business()["order_prefix"] or "BB").strip().upper()
    year = now().year
    stem = f"{prefix}-{year}-"
    last = db.session.scalar(db.select(Order.number).where(Order.number.like(stem + "%")).order_by(Order.id.desc()).limit(1))
    seq = 1
    if last:
        try:
            seq = int(last.rsplit("-", 1)[1]) + 1
        except ValueError:
            seq = db.session.scalar(db.select(db.func.count(Order.id)).where(Order.number.like(stem + "%"))) + 1
    while db.session.scalar(db.select(Order.id).filter_by(number=f"{stem}{seq:04d}")):
        seq += 1
    return f"{stem}{seq:04d}"


def tier_price(product, qty):
    """Unit price from the product's quantity tiers (highest tier the quantity reaches)."""
    price = None
    for tier in product.price_tiers if product else []:
        if qty >= tier.min_qty or price is None:
            price = tier.unit_price
    return price


def product_catalogue():
    """For the order form: id -> name, tiers, so picking a product fills the description and price."""
    rows = {}
    for p in db.session.scalars(db.select(Product).where(Product.is_active.is_(True)).order_by(Product.name)):
        rows[p.id] = {"name": p.name, "tiers": [[t.min_qty, float(t.unit_price)] for t in p.price_tiers],
                      "moq": p.moq}
    return rows


def log(order, text, kind="note", status=None, user=None):
    db.session.add(OrderEvent(order_id=order.id, kind=kind, status=status, text=(text or "")[:255],
                              user_id=user.id if user else None, at=now()))


def set_status(order, status, user, note=None):
    if status == order.status:
        return
    t = now()
    if status == "dispatched" and not order.dispatched_at:
        order.dispatched_at = t
    if status == "delivered":
        order.delivered_at = order.delivered_at or t
        order.dispatched_at = order.dispatched_at or t
    if status == "cancelled":
        order.cancel_reason = (note or "")[:255] or None
    # Stock reserved for the order: dispatch issues it, cancel releases it.
    # Runs before the status changes so a stock error leaves the order as it was.
    from ..erp.services import on_order_status
    stock_note = on_order_status(order, status, user)
    order.status = status
    log(order, note or "", "status", status, user)
    if stock_note:
        log(order, stock_note, "note", None, user)


def customer_for_lead(lead):
    src = db.session.scalar(db.select(CustomerSource).filter_by(kind="lead", source_id=lead.id))
    return db.session.get(Customer, src.customer_id) if src else None


def order_from_quote(lead, user):
    """Create an order from a website quote request: lines, contact, company, ship-to."""
    existing = db.session.scalar(db.select(Order).filter_by(quote_request_id=lead.id))
    if existing:
        return existing, False
    from ..calling.services import sync_customers
    sync_customers()
    customer = customer_for_lead(lead)
    company = customer.organisation if customer and customer.organisation else \
        find_or_create_company(lead.company, city=lead.city, state=lead.state)
    if customer and company and not customer.company_id:
        customer.company_id = company.id
    biz = business()
    gst = Decimal(biz["default_gst_rate"] or 5)
    t = now()
    order = Order(
        number=next_order_number(), quote_request_id=lead.id, company_id=company.id if company else None,
        customer_id=customer.id if customer else None,
        owner_id=(customer.owner_id if customer and customer.owner_id else user.id),
        status="confirmed", order_date=t.date(),
        due_date=lead.deadline or (t.date() + timedelta(days=int(biz["default_due_days"] or 14))),
        ship_name=lead.name, ship_phone=lead.phone, ship_address=lead.destination, ship_city=lead.city,
        ship_state=lead.state, created_by_id=user.id, notes=None,
    )
    db.session.add(order)
    for i, ql in enumerate(lead.lines):
        price = ql.quoted_unit_price
        if price is None and ql.product:
            price = tier_price(ql.product, ql.line_units or 0)
        order.lines.append(OrderLine(
            product_id=ql.product_id, description=(ql.product_name or ql.product_slug)[:255], colour=ql.colour_name,
            sizes=", ".join(f"{s.size_label}×{s.units}" for s in ql.sizes) or None,
            branding=", ".join(lead.branding_labels)[:255] or None,
            quantity=ql.line_units or 0, unit_price=price or 0, gst_rate=gst, sort_order=i,
        ))
    if not lead.lines:
        order.lines.append(OrderLine(description=(lead.product_category or "As per quote " + lead.reference)[:255],
                                     quantity=lead.quantity or 0, unit_price=0, gst_rate=gst,
                                     branding=", ".join(lead.branding_labels)[:255] or None))
    order.recalculate()
    if lead.quoted_total and not any(l.unit_price for l in order.lines) and order.lines:
        # Only a total was quoted: spread it as the unit price of the single line.
        line = order.lines[0]
        line.unit_price = money(Decimal(lead.quoted_total) / max(line.quantity, 1))
        order.recalculate()
    db.session.flush()
    lead.status = "won"
    if customer and customer.stage not in ("won", "do-not-call"):
        customer.stage = "won"
    if company:
        company.status = "active"
    log(order, f"Created from quote {lead.reference}", "status", "confirmed", user)
    db.session.commit()
    return order, True


# --------------------------------------------------------------------------- analytics

def fy_start(d: date) -> date:
    return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


def analytics_period(name, start=None, end=None):
    today = now().date()
    if name == "custom" and start and end:
        return min(start, end), max(start, end)
    if name == "fy":
        return fy_start(today), today
    if name == "month":
        return today.replace(day=1), today
    days = {"30d": 29, "90d": 89, "12m": 364}.get(name, 89)
    return today - timedelta(days=days), today


def _source_label(q):
    if q.utm_source:
        return q.utm_source.strip().lower()
    if q.referrer:
        host = urlparse(q.referrer).netloc.lower().removeprefix("www.")
        if host and "bossbrand" not in host:
            for name in ("google", "facebook", "instagram", "linkedin", "bing", "youtube", "whatsapp"):
                if name in host:
                    return name
            return host
    return "direct / unknown"


def _bars(pairs, limit=8):
    pairs = sorted(pairs.items(), key=lambda kv: -kv[1])[:limit]
    top = max((v for _, v in pairs), default=0) or 1
    return [{"label": k, "value": v, "pct": round(float(v) / float(top) * 100, 1)} for k, v in pairs]


def analytics(start: date, end: date):
    lo, hi = datetime.combine(start, time.min), datetime.combine(end, time.max)
    leads = db.session.scalars(db.select(QuoteRequest).where(QuoteRequest.created_at.between(lo, hi))).all()
    enquiries = db.session.scalar(db.select(db.func.count(ContactRequest.id)).where(ContactRequest.created_at.between(lo, hi))) or 0
    orders = db.session.scalars(db.select(Order).where(Order.order_date.between(start, end))).all()
    live = [o for o in orders if o.status != "cancelled"]
    payments = db.session.scalars(db.select(Payment).join(Order).where(Payment.paid_on.between(start, end),
                                                                      Order.status != "cancelled")).all()
    open_orders = db.session.scalars(db.select(Order).where(Order.status != "cancelled")).all()
    receivable = sum((o.balance for o in open_orders if o.balance > 0), Decimal(0))
    overdue_delivery = sum(1 for o in open_orders if o.is_late)

    # Funnel for the quote requests received in the period.
    lead_ids = [q.id for q in leads]
    srcs = {s.source_id: s.customer_id for s in db.session.scalars(
        db.select(CustomerSource).where(CustomerSource.kind == "lead", CustomerSource.source_id.in_(lead_ids)))} if lead_ids else {}
    cust_ids = set(srcs.values())
    claimed = {c.id for c in db.session.scalars(db.select(Customer).where(Customer.id.in_(cust_ids), Customer.owner_id.isnot(None)))} if cust_ids else set()
    talked = set(db.session.scalars(db.select(CallLog.customer_id).where(CallLog.customer_id.in_(cust_ids),
                                                                       CallLog.status == "completed").distinct())) if cust_ids else set()
    ordered_leads = set(db.session.scalars(db.select(Order.quote_request_id).where(
        Order.quote_request_id.in_(lead_ids), Order.status != "cancelled"))) if lead_ids else set()
    n = len(leads)
    stages = [
        ("Quote requests", n),
        ("Claimed by an RM", sum(1 for q in leads if srcs.get(q.id) in claimed)),
        ("Spoke to customer", sum(1 for q in leads if srcs.get(q.id) in talked)),
        ("Quoted", sum(1 for q in leads if q.status in ("quoted", "won") or q.quoted_total is not None)),
        ("Ordered", sum(1 for q in leads if q.status == "won" or q.id in ordered_leads)),
    ]
    funnel = [{"label": k, "value": v, "pct": round(v / n * 100) if n else 0} for k, v in stages]

    # Last 12 months: booked (order value) vs collected (payments)
    months = []
    first = date(end.year, end.month, 1)
    for i in range(11, -1, -1):
        y, m = divmod(first.year * 12 + first.month - 1 - i, 12)
        months.append(date(y, m + 1, 1))
    m_lo = months[0]
    booked, collected = {}, {}
    for o in db.session.scalars(db.select(Order).where(Order.order_date >= m_lo, Order.status != "cancelled")):
        k = o.order_date.replace(day=1)
        booked[k] = booked.get(k, Decimal(0)) + money(o.total)
    for p in db.session.scalars(db.select(Payment).join(Order).where(Payment.paid_on >= m_lo, Order.status != "cancelled")):
        k = p.paid_on.replace(day=1)
        collected[k] = collected.get(k, Decimal(0)) + money(p.amount)
    peak = max([*booked.values(), *collected.values(), Decimal(1)])
    monthly = [{"month": m, "booked": booked.get(m, Decimal(0)), "collected": collected.get(m, Decimal(0)),
                "bpct": round(float(booked.get(m, 0) / peak * 100), 1),
                "cpct": round(float(collected.get(m, 0) / peak * 100), 1)} for m in months]

    sources, categories, states = {}, {}, {}
    for q in leads:
        s = _source_label(q)
        sources[s] = sources.get(s, 0) + 1
        if q.product_category:
            categories[q.product_category] = categories.get(q.product_category, 0) + 1
        if q.state:
            states[q.state] = states.get(q.state, 0) + 1

    products, companies, rms, statuses = {}, {}, {}, {}
    for o in live:
        for line in o.lines:
            key = line.product.name if line.product else line.description
            p = products.setdefault(key, {"units": 0, "value": Decimal(0)})
            p["units"] += line.quantity or 0
            p["value"] += line.amount
        cname = o.company.name if o.company else (o.ship_name or "—")
        companies[cname] = companies.get(cname, Decimal(0)) + money(o.total)
        r = rms.setdefault(o.owner_id, {"user": o.owner, "orders": 0, "value": Decimal(0), "collected": Decimal(0)})
        r["orders"] += 1
        r["value"] += money(o.total)
    for o in orders:
        statuses[o.status] = statuses.get(o.status, 0) + 1
    for p in payments:
        if p.order.owner_id in rms:
            rms[p.order.owner_id]["collected"] += money(p.amount)
    top_products = sorted(products.items(), key=lambda kv: -kv[1]["value"])[:8]
    pmax = max((v["value"] for _, v in top_products), default=Decimal(1)) or Decimal(1)

    value = sum((money(o.total) for o in live), Decimal(0))
    return {
        "leads": n, "enquiries": enquiries, "orders": len(live), "value": value,
        "aov": money(value / len(live)) if live else Decimal(0),
        "collected": sum((money(p.amount) for p in payments), Decimal(0)),
        "receivable": receivable, "overdue_delivery": overdue_delivery,
        "conversion": round(funnel[-1]["value"] / n * 100) if n else 0,
        "cancelled": sum(1 for o in orders if o.status == "cancelled"),
        "funnel": funnel, "monthly": monthly,
        "sources": _bars(sources), "categories": _bars(categories), "states": _bars(states),
        "products": [{"label": k, "units": v["units"], "value": v["value"], "pct": round(float(v["value"] / pmax * 100), 1)}
                     for k, v in top_products],
        "companies": _bars(companies, 8),
        "rms": sorted(rms.values(), key=lambda r: -r["value"]),
        "statuses": statuses,
    }


def rm_users():
    from ..calling import CALL_ROLES
    return db.session.scalars(db.select(User).where(User.role.in_(CALL_ROLES), User.is_active.is_(True)).order_by(User.name)).all()
