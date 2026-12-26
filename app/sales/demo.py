"""`flask crm-demo` — sample companies, orders and payments on top of `flask calls-demo`.

Everything it adds hangs off companies with source "demo"; `--remove` deletes
those companies and their orders, and unlinks (never deletes) contacts.
"""
import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from ..calling.models import Customer
from ..calling.services import now
from ..extensions import db
from ..models import Product, User
from .models import Company, Order, OrderEvent, OrderLine, Payment, money
from .services import company_key, next_order_number, tier_price

INDUSTRIES = ("IT services", "Pharma", "Events", "Hospitality", "Logistics", "Education", "Manufacturing",
              "Interiors", "Automobile", "Startups", "Finance", "Sports", "Healthcare", "Real estate", "Fitness")
STATE_CODES = {"Karnataka": "29", "Gujarat": "24", "Maharashtra": "27", "Telangana": "36", "Tamil Nadu": "33",
               "Kerala": "32", "West Bengal": "19", "Punjab": "03", "Delhi": "07", "Uttar Pradesh": "09",
               "Andhra Pradesh": "37", "Rajasthan": "08", "Haryana": "06", "Madhya Pradesh": "23", "Bihar": "10"}
GENERIC = (("Classic round-neck tee, 180 GSM", 189), ("Pique polo with collar", 349), ("Fleece hoodie", 649),
           ("Embroidered cap", 129), ("Canvas tote bag", 99), ("Steel bottle 750 ml", 279), ("Welcome kit box", 899))
COLOURS = ("Navy", "Black", "White", "Bottle green", "Maroon", "Grey melange", "Royal blue")
BRANDING = ("Front chest embroidery", "Back screen print", "Left chest print + sleeve logo", "Laser engraving", "DTF print")
SIZES = ("S×{a}, M×{b}, L×{c}, XL×{d}",)


def _gstin(state, rng):
    code = STATE_CODES.get(state, "29")
    letters = "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(5))
    return f"{code}{letters}{rng.randint(1000, 9999)}{rng.choice('ABCDEFGH')}1Z{rng.choice('123456789')}"


def seed_demo(echo=print):
    customers = db.session.scalars(db.select(Customer).filter_by(source="demo").order_by(Customer.id)).all()
    if not customers:
        echo("Run `flask calls-demo` first — the sales demo builds on its sample customers.")
        return
    if db.session.scalar(db.select(Company.id).filter_by(source="demo").limit(1)):
        echo("Sales demo data is already loaded. Run `flask crm-demo --remove` first to reload it.")
        return
    rng = random.Random(1124)
    t = now()
    today = t.date()
    products = db.session.scalars(db.select(Product).where(Product.is_active.is_(True))).all()
    fallback_owner = db.session.scalar(db.select(User).filter_by(role="admin").order_by(User.id))

    companies = []
    for i, c in enumerate(customers):
        if not c.company:
            continue
        key = company_key(c.company)
        company = db.session.scalar(db.select(Company).filter_by(name_key=key))
        if company is None:
            company = Company(name=c.company, name_key=key)
            db.session.add(company)
        company.source = "demo"
        company.industry = company.industry or INDUSTRIES[i % len(INDUSTRIES)]
        company.city, company.state = company.city or c.city, company.state or c.state
        company.owner_id = company.owner_id or c.owner_id
        company.status = "prospect"
        if rng.random() < 0.7:
            company.gstin = _gstin(c.state, rng)
            company.legal_name = c.company + " Pvt Ltd"
            company.address = f"{rng.randint(2, 480)}, {rng.choice(['MG Road', 'Industrial Area Phase 2', 'Ring Road', 'Station Road', 'Tech Park'])}"
            company.pincode = str(rng.randint(110001, 799999))
            company.email = "accounts@" + key.replace(" ", "") + ".demo"
        db.session.flush()
        c.company_id = company.id
        companies.append((company, c))

    orders = payments = 0
    for company, contact in companies:
        if contact.stage not in ("won", "quoted", "interested") and rng.random() < 0.6:
            continue
        for _ in range(rng.choice([1, 1, 1, 2, 2, 3])):
            age = rng.randint(0, 120)
            od = today - timedelta(days=age)
            created = datetime.combine(od, time(rng.randint(10, 18), rng.randint(0, 59)))
            order = Order(
                number=next_order_number(), company_id=company.id, customer_id=contact.id,
                owner_id=contact.owner_id or (fallback_owner.id if fallback_owner else None),
                status="confirmed", order_date=od, due_date=od + timedelta(days=rng.choice([10, 14, 21])),
                ship_name=contact.name, ship_phone=contact.phone, ship_address=company.address or "Office reception",
                ship_city=company.city, ship_state=company.state, ship_pincode=company.pincode,
                customer_po=f"PO/{od.year}/{rng.randint(100, 999)}" if rng.random() < 0.5 else None,
                shipping_charge=Decimal(rng.choice([0, 0, 450, 900])),
                discount=Decimal(rng.choice([0, 0, 0, 500, 1500])),
                internal_notes="[demo] sample order", created_at=created,
            )
            db.session.add(order)
            for k in range(rng.choice([1, 1, 2, 3])):
                qty = rng.choice([50, 75, 100, 150, 200, 250, 300, 500])
                if products and rng.random() < 0.6:
                    p = rng.choice(products)
                    desc, price, pid = p.name, tier_price(p, qty) or Decimal(rng.choice([149, 249, 399])), p.id
                else:
                    desc, price = rng.choice(GENERIC)
                    pid = None
                a, b = qty // 5, qty // 3
                order.lines.append(OrderLine(
                    product_id=pid, description=desc, colour=rng.choice(COLOURS), branding=rng.choice(BRANDING),
                    sizes=SIZES[0].format(a=a, b=b, c=qty - a - b - qty // 10, d=qty // 10), quantity=qty,
                    unit_price=money(price), gst_rate=Decimal("5") if price <= 1000 else Decimal("12"), sort_order=k,
                ))
            order.recalculate()
            db.session.flush()

            # Status by age: older orders are further along; a few are late or cancelled.
            if age > 45:
                status = rng.choice(["delivered"] * 6 + ["cancelled"])
            elif age > 20:
                status = rng.choice(["delivered", "delivered", "dispatched", "ready", "in-production"])
            elif age > 7:
                status = rng.choice(["in-production", "in-production", "ready", "dispatched"])
            else:
                status = rng.choice(["confirmed", "confirmed", "in-production"])
            db.session.add(OrderEvent(order_id=order.id, kind="status", status="confirmed", text="Order created", at=created,
                                      user_id=order.owner_id))
            step_at = created
            flow = ["in-production", "ready", "dispatched", "delivered"]
            for s in (flow[:flow.index(status) + 1] if status in flow else []):
                step_at = min(step_at + timedelta(days=rng.randint(2, 6)), t - timedelta(hours=1))
                db.session.add(OrderEvent(order_id=order.id, kind="status", status=s, at=step_at, user_id=order.owner_id))
                if s == "dispatched":
                    order.dispatched_at = step_at
                    order.courier = rng.choice(["Delhivery", "Blue Dart", "DTDC", "Own vehicle"])
                    order.tracking_no = str(rng.randint(10 ** 10, 10 ** 11))
                if s == "delivered":
                    order.delivered_at = step_at
            if status == "cancelled":
                order.cancel_reason = rng.choice(["Event postponed", "Budget not approved"])
                db.session.add(OrderEvent(order_id=order.id, kind="status", status="cancelled", text=order.cancel_reason,
                                          at=created + timedelta(days=2), user_id=order.owner_id))
            order.status = status

            if status != "cancelled":
                total = money(order.total)
                plan = rng.random()
                if status == "delivered":
                    parts = [total] if plan < 0.5 else ([money(total / 2), total - money(total / 2)] if plan < 0.85 else [money(total / 2)])
                elif status in ("dispatched", "ready"):
                    parts = [money(total / 2)] if plan < 0.7 else [total]
                else:
                    parts = [money(total / 2)] if plan < 0.6 else []
                when = od
                for part in parts:
                    when = min(when + timedelta(days=rng.randint(0, 12)), today)
                    db.session.add(Payment(order_id=order.id, paid_on=when, amount=part,
                                           mode=rng.choice(["neft-rtgs", "neft-rtgs", "upi", "imps", "cheque"]),
                                           reference=f"UTR{rng.randint(10 ** 9, 10 ** 10)}", created_by_id=order.owner_id))
                    db.session.add(OrderEvent(order_id=order.id, kind="payment", text=f"Payment ₹{part:,.2f} received",
                                              at=datetime.combine(when, time(15, 0)), user_id=order.owner_id))
                    payments += 1
                db.session.flush()
                db.session.refresh(order)
                order.recalculate()
                company.status = "active"
            orders += 1
    db.session.commit()
    echo(f"✓ Sales demo: {len(companies)} companies, {orders} orders, {payments} payments over the last 4 months.")
    echo("  Remove it later with: flask --app run.py crm-demo --remove")


def remove_demo(echo=print):
    demo = db.select(Company.id).filter_by(source="demo")
    n_orders = 0
    from ..erp.services import release
    for o in db.session.scalars(db.select(Order).where(Order.company_id.in_(demo))):
        for r in o.reservations:  # hand reserved stock back first
            release(r)
        db.session.delete(o)
        n_orders += 1
    db.session.flush()
    db.session.execute(db.update(Customer).where(Customer.company_id.in_(demo)).values(company_id=None))
    n_comp = db.session.execute(db.delete(Company).where(Company.source == "demo")).rowcount
    db.session.commit()
    echo(f"✓ Removed {n_comp} demo companies and {n_orders} demo orders (with their payments). Contacts were kept.")
