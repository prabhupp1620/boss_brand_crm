"""`flask erp-demo` — sample warehouses, stock items, suppliers, purchase orders,
goods receipts, bills and order reservations. Local databases only.

Everything it adds is tagged "[demo]" (in notes / internal notes), and
`--remove` deletes exactly those rows and everything hanging off them.
"""
import random
from datetime import timedelta
from decimal import Decimal

from ..calling.services import now
from ..extensions import db
from ..models import User
from ..sales.models import Order
from .models import (
    Bill, BillPayment, Item, PurchaseLine, PurchaseOrder, Receipt, ReceiptLine, Reservation, StockLevel, StockMove,
    Supplier, Warehouse,
)
from .services import StockError, bill_from_receipt, issue, next_number, post_move, receive, reserve

TAG = "[demo]"

SUPPLIERS = [
    # name, category, contact, city, state, gstin, terms
    ("Tiruppur Knit Mills", "blanks", "R. Senthil", "Tiruppur", "Tamil Nadu", "33AAKCT4821M1Z6", 30),
    ("Ludhiana Fleece Works", "blanks", "Harpreet Gill", "Ludhiana", "Punjab", "03AAFFL7210K1Z2", 45),
    ("Surat Fabric House", "fabric", "Mehul Shah", "Surat", "Gujarat", "24AAGFS3391P1Z9", 30),
    ("Peenya Print Studio", "printing", "Kiran Rao", "Bengaluru", "Karnataka", "29AAPFP5532H1Z4", 15),
    ("Bharat Trims & Labels", "trims", "Asha Nair", "Bengaluru", "Karnataka", "29AABFB8810Q1Z1", 30),
    ("PackRight Cartons", "packaging", "Imran Pasha", "Hosur", "Tamil Nadu", "33AACFP6624E1Z8", 21),
]

COLOUR_CODES = {"Black": "BLK", "White": "WHT", "Navy": "NVY"}


def _items_spec():
    spec = []
    for colour in ("Black", "White", "Navy"):
        for size in ("S", "M", "L", "XL"):
            spec.append((f"RN180-{COLOUR_CODES[colour]}-{size}", "Round neck tee 180 GSM", "blank", "pcs", colour, size,
                         "6109", 5, 150, 400, Decimal("118"), "Tiruppur Knit Mills"))
    for colour in ("Navy", "White"):
        for size in ("M", "L", "XL"):
            spec.append((f"POLO220-{COLOUR_CODES[colour]}-{size}", "Pique polo 220 GSM", "blank", "pcs", colour, size,
                         "6105", 5, 80, 200, Decimal("214"), "Tiruppur Knit Mills"))
    for size in ("M", "L", "XL"):
        spec.append((f"HOOD320-BLK-{size}", "Fleece hoodie 320 GSM", "blank", "pcs", "Black", size,
                     "6110", 12, 40, 100, Decimal("436"), "Ludhiana Fleece Works"))
    spec += [
        ("FAB-JERSEY-180", "Cotton jersey 180 GSM", "fabric", "kg", "Greige", None, "6006", 5, 100, 300, Decimal("312"), "Surat Fabric House"),
        ("FAB-RIB-1X1", "1x1 rib for collars", "fabric", "kg", "Assorted", None, "6006", 5, 20, 60, Decimal("356"), "Surat Fabric House"),
        ("TRM-NECKLBL", "Woven neck label (brand)", "trim", "pcs", None, None, "5807", 12, 2000, 5000, Decimal("1.40"), "Bharat Trims & Labels"),
        ("TRM-CARELBL", "Printed care label", "trim", "pcs", None, None, "4821", 12, 2000, 5000, Decimal("0.55"), "Bharat Trims & Labels"),
        ("TRM-THREAD-BLK", "Polyester thread cone, black", "trim", "pcs", "Black", None, "5401", 12, 20, 50, Decimal("62"), "Bharat Trims & Labels"),
        ("PKG-POLY-1216", "Poly bag 12x16 with flap", "packaging", "pcs", None, None, "3923", 18, 1500, 5000, Decimal("1.10"), "PackRight Cartons"),
        ("PKG-CARTON-5PLY", "5-ply master carton", "packaging", "pcs", None, None, "4819", 18, 60, 200, Decimal("38"), "PackRight Cartons"),
        ("PKG-KITBOX", "Welcome kit box, magnetic lid", "packaging", "pcs", "Black", None, "4819", 18, 50, 150, Decimal("96"), "PackRight Cartons"),
    ]
    return spec


def seed_demo(echo=print):
    if db.session.scalar(db.select(Supplier.id).where(Supplier.notes.like(f"%{TAG}%")).limit(1)):
        echo("ERP demo data is already there. Run `flask erp-demo --remove` first to start again.")
        return
    rng = random.Random(42)
    user = db.session.scalar(db.select(User).where(User.role == "admin").order_by(User.id).limit(1))
    t0 = now()

    has_default = db.session.scalar(db.select(Warehouse.id).where(Warehouse.is_default.is_(True)).limit(1))
    main = Warehouse(code="BLR-STORE", name="Factory store, Peenya", address="Plot 14, 2nd Phase, Peenya Industrial Area, Bengaluru 560058",
                     is_default=not has_default, notes=f"Blanks, fabric and packaging {TAG}")
    unit = Warehouse(code="BLR-PRINT", name="Print & embroidery unit", address="Rajajinagar, Bengaluru 560010",
                     notes=f"Work in progress and trims {TAG}")
    db.session.add_all([main, unit])

    suppliers = {}
    for name, cat, contact, city, state, gstin, terms in SUPPLIERS:
        s = Supplier(name=name, category=cat, contact_person=contact, city=city, state=state, gstin=gstin, pan=gstin[2:12],
                     phone=f"98{rng.randint(10000000, 99999999)}", email=f"orders@{name.split()[0].lower()}.example.com",
                     payment_terms_days=terms, bank_name="HDFC Bank", bank_account=str(rng.randint(10**11, 10**12 - 1)),
                     bank_ifsc=f"HDFC000{rng.randint(1000, 9999)}", notes=TAG)
        db.session.add(s)
        suppliers[name] = s
    db.session.flush()

    items = {}
    for sku, name, kind, unit_, colour, size, hsn, gst, reorder, reorder_qty, cost, sup in _items_spec():
        it = Item(sku=sku, name=name, kind=kind, unit=unit_, colour=colour, size=size, hsn=hsn, gst_rate=gst,
                  reorder_level=reorder, reorder_qty=reorder_qty, supplier_id=suppliers[sup].id, notes=TAG)
        db.session.add(it)
        items[sku] = it
    db.session.flush()

    # Opening stock, 60 days back. A few deliberately end up below the reorder level.
    opening_at = t0 - timedelta(days=60)
    for sku, it in items.items():
        low = sku in ("RN180-NVY-XL", "POLO220-WHT-M", "PKG-KITBOX", "TRM-NECKLBL", "HOOD320-BLK-XL")
        base = float(it.reorder_level) * (rng.uniform(0.3, 0.8) if low else rng.uniform(1.8, 4.0))
        q = Decimal(int(base)) if it.unit == "pcs" else Decimal(str(round(base, 1)))
        m = post_move(it, main.id, q, "opening", user, unit_cost=_cost(it, sku), note="Opening stock")
        m.at = opening_at
    # some trims live at the print unit
    for sku in ("TRM-THREAD-BLK", "TRM-NECKLBL"):
        m = post_move(items[sku], unit.id, Decimal(15 if sku == "TRM-THREAD-BLK" else 600), "opening", user,
                      unit_cost=_cost(items[sku], sku), note="Opening stock")
        m.at = opening_at

    def po(supplier, lines, days_ago, expected_in, status="sent", sales_order=None, freight=0):
        p = PurchaseOrder(number=next_number(PurchaseOrder, "PO"), supplier_id=suppliers[supplier].id, warehouse_id=main.id,
                          sales_order_id=sales_order.id if sales_order else None, status="draft",
                          order_date=(t0 - timedelta(days=days_ago)).date(),
                          expected_date=(t0 - timedelta(days=days_ago - expected_in)).date(),
                          shipping_charge=Decimal(freight), internal_notes=TAG, created_by_id=user.id if user else None)
        db.session.add(p)
        for i, (sku_or_desc, q, price) in enumerate(lines):
            it = items.get(sku_or_desc)
            p.lines.append(PurchaseLine(item_id=it.id if it else None, item=it,
                                        description=(f"{it.name} · {it.variant}" if it and it.variant else (it.name if it else sku_or_desc)),
                                        quantity=Decimal(q), unit_price=Decimal(price), gst_rate=it.gst_rate if it else Decimal(18),
                                        sort_order=i))
        p.recalculate()
        db.session.flush()
        if status != "draft":
            p.status, p.sent_at = "sent", t0 - timedelta(days=days_ago)
        return p

    def grn(p, fraction, days_ago, invoice, rejected=0):
        rows = [(l, (l.quantity * Decimal(fraction)).quantize(Decimal("1")), Decimal(rejected) if i == 0 else 0)
                for i, l in enumerate(p.lines)]
        g = receive(p, rows, (t0 - timedelta(days=days_ago)).date(), p.warehouse_id, user, invoice)
        for m in db.session.scalars(db.select(StockMove).filter_by(ref_type="grn", ref_id=g.id)):
            m.at = t0 - timedelta(days=days_ago, hours=-3)
        return g

    def bill(g, days_ago, paid_fraction=0, pay_days_ago=None):
        b = bill_from_receipt(g, g.supplier_invoice_no, (t0 - timedelta(days=days_ago)).date(), user)
        if paid_fraction:
            amount = (b.total * Decimal(paid_fraction)).quantize(Decimal("0.01"))
            b.payments.append(BillPayment(paid_on=(t0 - timedelta(days=pay_days_ago or days_ago - 5)).date(), amount=amount,
                                          mode="neft-rtgs", reference=f"UTR{rng.randint(10**9, 10**10 - 1)}",
                                          created_by_id=user.id if user else None))
            b.recalculate()
        return b

    # 1. Tees fully received and paid
    p1 = po("Tiruppur Knit Mills", [("RN180-BLK-M", 300, "116.00"), ("RN180-BLK-L", 300, "116.00"),
                                    ("RN180-WHT-M", 200, "112.00"), ("RN180-WHT-L", 200, "112.00")], 38, 10, freight=1800)
    g1 = grn(p1, 1, 27, "TKM/2026/1184")
    bill(g1, 27, 1, 5)
    # 2. Hoodies part received, bill unpaid
    p2 = po("Ludhiana Fleece Works", [("HOOD320-BLK-M", 120, "432.00"), ("HOOD320-BLK-L", 120, "432.00"),
                                      ("HOOD320-BLK-XL", 80, "432.00")], 16, 9, freight=2400)
    g2 = grn(p2, Decimal("0.5"), 6, "LFW-0937", rejected=4)
    bill(g2, 6)
    # 3. Fabric sent, now late
    po("Surat Fabric House", [("FAB-JERSEY-180", 250, "308.00"), ("FAB-RIB-1X1", 40, "350.00")], 12, 9)
    # 4. Labels sent, due next week
    po("Bharat Trims & Labels", [("TRM-NECKLBL", 5000, "1.35"), ("TRM-CARELBL", 5000, "0.52")], 3, 10)
    # 5. Packaging draft (from low stock)
    po("PackRight Cartons", [("PKG-KITBOX", 150, "94.00"), ("PKG-POLY-1216", 5000, "1.05")], 1, 7, status="draft")

    # 6. Printing job work for a customer order: received, part paid, overdue
    open_orders = db.session.scalars(db.select(Order).where(Order.status.in_(("confirmed", "in-production")))
                                     .order_by(Order.order_date.desc()).limit(4)).all()
    target = open_orders[0] if open_orders else None
    p6 = po("Peenya Print Studio", [("Screen print, 2 colours, front chest — job work", 300, "14.00"),
                                    ("Embroidery, left chest logo up to 8k stitches", 120, "22.00")], 34, 6, sales_order=target)
    g6 = grn(p6, 1, 26, "PPS-2211")
    bill(g6, 26, Decimal("0.4"), 18)

    # 7. Cancelled
    pc = po("Tiruppur Knit Mills", [("POLO220-NVY-L", 150, "210.00")], 20, 10)
    pc.status, pc.cancel_reason = "cancelled", "Customer switched to round-neck tees"

    # Reservations on open sales orders, one partly issued to production
    n_res = 0
    for order, picks in zip(open_orders, (
            [("RN180-BLK-M", 60), ("RN180-BLK-L", 80), ("PKG-POLY-1216", 140)],
            [("POLO220-NVY-M", 25), ("POLO220-NVY-L", 30), ("TRM-NECKLBL", 55)],
            [("HOOD320-BLK-L", 20), ("PKG-CARTON-5PLY", 4)])):
        for sku, q in picks:
            try:
                r = reserve(order, items[sku], main.id, q, user, f"For {order.number} {TAG}")
                n_res += 1
            except StockError:
                continue
            if order.status == "in-production" and sku.startswith(("RN180", "POLO")):
                issue(r, user, Decimal(q) / 2)

    db.session.commit()
    echo(f"✓ ERP demo: 2 warehouses, {len(suppliers)} suppliers, {len(items)} stock items with opening stock, "
         f"7 purchase orders (3 receipts, 3 bills), {n_res} reservations on open orders.")


def _cost(item, sku):
    return next(c for s, *_, c, _sup in _items_spec() if s == sku)


def remove_demo(echo=print):
    sup_ids = db.select(Supplier.id).where(Supplier.notes.like(f"%{TAG}%"))
    item_ids = db.select(Item.id).where(Item.notes.like(f"%{TAG}%"))
    po_ids = db.select(PurchaseOrder.id).where(db.or_(PurchaseOrder.supplier_id.in_(sup_ids),
                                                      PurchaseOrder.internal_notes.like(f"%{TAG}%")))
    n_bills = 0
    for b in db.session.scalars(db.select(Bill).where(Bill.supplier_id.in_(sup_ids))):
        db.session.delete(b)
        n_bills += 1
    db.session.flush()
    receipt_ids = db.select(Receipt.id).where(Receipt.po_id.in_(po_ids))
    db.session.execute(db.delete(ReceiptLine).where(ReceiptLine.receipt_id.in_(receipt_ids)))
    db.session.execute(db.delete(Receipt).where(Receipt.po_id.in_(po_ids)))
    db.session.execute(db.delete(PurchaseLine).where(PurchaseLine.po_id.in_(po_ids)))
    n_pos = db.session.execute(db.delete(PurchaseOrder).where(PurchaseOrder.id.in_(po_ids))).rowcount
    n_res = db.session.execute(db.delete(Reservation).where(Reservation.item_id.in_(item_ids))).rowcount
    db.session.execute(db.delete(StockMove).where(StockMove.item_id.in_(item_ids)))
    db.session.execute(db.delete(StockLevel).where(StockLevel.item_id.in_(item_ids)))
    n_items = db.session.execute(db.delete(Item).where(Item.notes.like(f"%{TAG}%"))).rowcount
    n_sup = db.session.execute(db.delete(Supplier).where(Supplier.notes.like(f"%{TAG}%"))).rowcount
    n_wh = 0
    for w in db.session.scalars(db.select(Warehouse).where(Warehouse.notes.like(f"%{TAG}%"))):
        if not db.session.scalar(db.select(StockMove.id).filter_by(warehouse_id=w.id).limit(1)):
            db.session.execute(db.delete(StockLevel).where(StockLevel.warehouse_id == w.id))
            db.session.delete(w)
            n_wh += 1
    db.session.commit()
    echo(f"✓ Removed {n_items} demo items, {n_sup} suppliers, {n_pos} purchase orders, {n_bills} bills, "
         f"{n_res} reservations and {n_wh} warehouses.")
