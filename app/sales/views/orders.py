import csv
import io
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...calling import can_manage, guard
from ...calling.models import Customer
from ...calling.services import now
from ...extensions import db
from ...models import Product, QuoteRequest
from ..forms import OrderForm, PaymentForm, StatusForm
from ..models import (
    OPEN_ORDER_STATUSES, ORDER_FLOW, ORDER_STATUSES, Company, Order, OrderLine, Payment, label, money,
)
from ..services import log, next_order_number, order_from_quote, product_catalogue, rm_users, set_status
from ..settings_store import business

orders_bp = Blueprint("orders", __name__, url_prefix="/orders")
guard(orders_bp)

PER_PAGE = 20


def _get(oid) -> Order:
    return db.session.get(Order, oid) or abort(404)


def _date(raw):
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date() if raw else None
    except ValueError:
        return None


def _filtered():
    f = {"q": (request.args.get("q") or "").strip(), "status": request.args.get("status", ""),
         "pay": request.args.get("pay", ""), "owner": request.args.get("owner", 0, type=int),
         "company": request.args.get("company", 0, type=int),
         "start": _date(request.args.get("from")), "end": _date(request.args.get("to"))}
    stmt = db.select(Order).outerjoin(Company, Order.company_id == Company.id)
    if f["status"] == "open":
        stmt = stmt.where(Order.status.in_(OPEN_ORDER_STATUSES))
    elif f["status"] == "late":
        stmt = stmt.where(Order.status.in_(("confirmed", "in-production", "ready")), Order.due_date < now().date())
    elif f["status"] in ORDER_STATUSES:
        stmt = stmt.where(Order.status == f["status"])
    if f["pay"] == "unpaid":
        stmt = stmt.where(Order.paid <= 0, Order.total > 0, Order.status != "cancelled")
    elif f["pay"] == "partial":
        stmt = stmt.where(Order.paid > 0, Order.paid < Order.total, Order.status != "cancelled")
    elif f["pay"] == "due":
        stmt = stmt.where(Order.paid < Order.total, Order.status != "cancelled")
    elif f["pay"] == "paid":
        stmt = stmt.where(Order.paid >= Order.total, Order.total > 0)
    if f["owner"]:
        stmt = stmt.where(Order.owner_id == f["owner"])
    if f["company"]:
        stmt = stmt.where(Order.company_id == f["company"])
    if f["start"]:
        stmt = stmt.where(Order.order_date >= f["start"])
    if f["end"]:
        stmt = stmt.where(Order.order_date <= f["end"])
    if f["q"]:
        like = f"%{f['q']}%"
        stmt = stmt.where(db.or_(Order.number.ilike(like), Company.name.ilike(like), Order.ship_name.ilike(like),
                                 Order.customer_po.ilike(like), Order.tracking_no.ilike(like)))
    return stmt, f


@orders_bp.route("/")
def index():
    stmt, f = _filtered()
    sub = stmt.where(Order.status != "cancelled").with_only_columns(Order.total, Order.paid).subquery()
    totals = db.session.execute(
        db.select(db.func.count(), db.func.coalesce(db.func.sum(sub.c.total), 0), db.func.coalesce(db.func.sum(sub.c.paid), 0))
    ).one()
    pagination = db.paginate(stmt.order_by(Order.order_date.desc(), Order.id.desc()),
                             page=request.args.get("page", 1, type=int), per_page=PER_PAGE, error_out=False)
    counts = dict(db.session.execute(db.select(Order.status, db.func.count(Order.id)).group_by(Order.status)).all())
    late = db.session.scalar(db.select(db.func.count(Order.id)).where(
        Order.status.in_(("confirmed", "in-production", "ready")), Order.due_date < now().date())) or 0
    args = {k: v for k, v in request.args.items() if k != "page" and v}
    return render_template(
        "sales/orders/index.html", pagination=pagination, orders=pagination.items, f=f, args=args, counts=counts,
        late=late, statuses=ORDER_STATUSES, rms=rm_users(),
        totals={"n": totals[0], "value": money(totals[1]), "paid": money(totals[2]), "due": money(totals[1]) - money(totals[2])},
    )


@orders_bp.route("/export.csv")
def export():
    stmt, _ = _filtered()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Order", "Date", "Due", "Status", "Company", "Contact", "RM", "Units", "Subtotal", "Discount", "GST",
                "Shipping", "Total", "Paid", "Balance", "Customer PO", "Courier", "Tracking"])
    for o in db.session.scalars(stmt.order_by(Order.order_date.desc()).limit(20000)):
        w.writerow([o.number, o.order_date, o.due_date or "", o.status, o.company.name if o.company else "",
                    o.customer.name if o.customer else (o.ship_name or ""), o.owner.name if o.owner else "", o.units,
                    o.subtotal, o.discount, o.tax_total, o.shipping_charge, o.total, o.paid, o.balance,
                    o.customer_po or "", o.courier or "", o.tracking_no or ""])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=orders-{now():%Y%m%d}.csv"})


# --------------------------------------------------------------------------- create / edit

def _choices(form):
    companies = db.session.scalars(db.select(Company).where(Company.status != "inactive").order_by(Company.name)).all()
    form.company_id.choices = [(0, "— none / individual —")] + [(c.id, c.name) for c in companies]
    customers = db.session.scalars(db.select(Customer).order_by(Customer.name).limit(2000)).all()
    form.customer_id.choices = [(0, "— none —")] + [
        (c.id, c.name + (f" · {c.organisation.name}" if c.organisation else (f" · {c.company}" if c.company else "")))
        for c in customers]
    form.owner_id.choices = [(0, "— none —")] + [(u.id, u.name) for u in rm_users()]


def _parse_lines():
    """Read the repeating line rows. Returns (lines, errors)."""
    g = request.form.getlist
    cols = zip(g("line_product"), g("line_desc"), g("line_colour"), g("line_sizes"), g("line_branding"),
               g("line_qty"), g("line_price"), g("line_gst"))
    lines, errors = [], []
    for i, (pid, desc, colour, sizes, branding, qty, price, gst) in enumerate(cols, 1):
        desc = (desc or "").strip()
        if not desc and not (qty or "").strip() and not (price or "").strip():
            continue  # empty row
        try:
            q = int(qty or 0)
            p = money(Decimal(price or 0))
            r = money(Decimal(gst or 0))
        except (ValueError, InvalidOperation):
            errors.append(f"Line {i}: quantity, price and GST must be numbers.")
            continue
        if not desc:
            errors.append(f"Line {i}: add a description.")
        if q <= 0:
            errors.append(f"Line {i}: quantity must be more than 0.")
        if p < 0 or not (0 <= r <= 28):
            errors.append(f"Line {i}: price can't be negative and GST must be 0–28%.")
        product_id = int(pid) if (pid or "").isdigit() and db.session.get(Product, int(pid)) else None
        lines.append(OrderLine(product_id=product_id, description=desc[:255], colour=(colour or "").strip()[:80] or None,
                               sizes=(sizes or "").strip()[:255] or None, branding=(branding or "").strip()[:255] or None,
                               quantity=q, unit_price=p, gst_rate=r, sort_order=len(lines)))
    if not lines and not errors:
        errors.append("Add at least one line.")
    return lines, errors


def _apply(order, form, lines):
    order.company_id = form.company_id.data or None
    order.customer_id = form.customer_id.data or None
    customer = db.session.get(Customer, order.customer_id) if order.customer_id else None
    if customer and not order.company_id and customer.company_id:
        order.company_id = customer.company_id
    order.owner_id = form.owner_id.data or None
    order.order_date, order.due_date = form.order_date.data, form.due_date.data
    for f in ("customer_po", "ship_name", "ship_phone", "ship_address", "ship_city", "ship_state", "ship_pincode",
              "notes", "internal_notes"):
        setattr(order, f, (getattr(form, f).data or "").strip() or None)
    company = db.session.get(Company, order.company_id) if order.company_id else None
    # Empty ship-to falls back to the contact / company billing details.
    if not order.ship_name:
        order.ship_name = customer.name if customer else (company.name if company else None)
    if not order.ship_phone and customer:
        order.ship_phone = customer.phone
    if company and not order.ship_address:
        order.ship_address, order.ship_city = company.address, order.ship_city or company.city
        order.ship_state, order.ship_pincode = order.ship_state or company.state, order.ship_pincode or company.pincode
    order.discount = money(form.discount.data)
    order.shipping_charge = money(form.shipping_charge.data)
    order.lines[:] = []
    db.session.flush()
    for line in lines:
        order.lines.append(line)
    order.recalculate()
    if company and company.status == "prospect":
        company.status = "active"


def _render_form(form, order, lines, title):
    biz = business()
    return render_template("sales/orders/form.html", form=form, order=order, lines=lines, title=title,
                           catalogue=product_catalogue(), default_gst=biz["default_gst_rate"],
                           products=db.session.scalars(db.select(Product).where(Product.is_active.is_(True)).order_by(Product.name)).all())


@orders_bp.route("/new", methods=["GET", "POST"])
def create():
    form = OrderForm()
    _choices(form)
    lines = []
    if request.method == "GET":
        biz = business()
        form.order_date.data = now().date()
        form.due_date.data = now().date() + timedelta(days=int(biz["default_due_days"] or 14))
        form.owner_id.data = current_user.id
        form.discount.data = form.shipping_charge.data = Decimal(0)
        cust = db.session.get(Customer, request.args.get("customer", 0, type=int) or 0)
        if cust:
            form.customer_id.data = cust.id
            form.company_id.data = cust.company_id or 0
            form.owner_id.data = cust.owner_id or current_user.id
        comp = request.args.get("company", 0, type=int)
        if comp:
            form.company_id.data = comp
    if form.validate_on_submit():
        lines, errors = _parse_lines()
        if not errors:
            order = Order(number=next_order_number(), status="confirmed", created_by_id=current_user.id)
            db.session.add(order)
            _apply(order, form, lines)
            db.session.flush()
            log(order, "Order created", "status", "confirmed", current_user)
            db.session.commit()
            flash(f"Order {order.number} created — total ₹{order.total:,.2f}.", "success")
            return redirect(url_for("orders.view", oid=order.id))
        for e in errors:
            flash(e, "error")
    elif request.method == "POST":
        lines, _ = _parse_lines()
    return _render_form(form, None, lines, "New order")


@orders_bp.route("/from-quote/<int:lead_id>", methods=["POST"])
def from_quote(lead_id):
    lead = db.session.get(QuoteRequest, lead_id) or abort(404)
    order, created = order_from_quote(lead, current_user)
    if created:
        flash(f"Order {order.number} created from {lead.reference}. Check prices and GST, then edit if needed.", "success")
    else:
        flash(f"{lead.reference} is already order {order.number}.", "warning")
    return redirect(url_for("orders.view", oid=order.id))


@orders_bp.route("/<int:oid>/edit", methods=["GET", "POST"])
def edit(oid):
    order = _get(oid)
    if order.status == "cancelled":
        flash("Cancelled orders can't be edited.", "error")
        return redirect(url_for("orders.view", oid=order.id))
    form = OrderForm(obj=order)
    _choices(form)
    lines = order.lines
    if request.method == "GET":
        form.company_id.data, form.customer_id.data = order.company_id or 0, order.customer_id or 0
        form.owner_id.data = order.owner_id or 0
    if form.validate_on_submit():
        lines, errors = _parse_lines()
        if not errors:
            before = money(order.total)
            _apply(order, form, lines)
            log(order, f"Order edited (total ₹{before:,.2f} → ₹{order.total:,.2f})" if before != order.total else "Order edited",
                "edit", None, current_user)
            db.session.commit()
            flash(f"Order {order.number} saved.", "success")
            return redirect(url_for("orders.view", oid=order.id))
        for e in errors:
            flash(e, "error")
    elif request.method == "POST":
        lines, _ = _parse_lines()
    return _render_form(form, order, lines, f"Edit {order.number}")


# --------------------------------------------------------------------------- view & actions

@orders_bp.route("/<int:oid>")
def view(oid):
    order = _get(oid)
    sform = StatusForm(status=order.status, courier=order.courier, tracking_no=order.tracking_no)
    pform = PaymentForm(paid_on=now().date(), amount=order.balance if order.balance > 0 else None)
    biz = business()
    breakup, intra = order.tax_breakup(biz["state"])
    from ...erp.views.stock import reserve_form_for
    rform = reserve_form_for(order)
    return render_template("sales/orders/view.html", order=order, sform=sform, pform=pform, flow=ORDER_FLOW,
                           breakup=breakup, intra=intra, biz=biz, rform=rform)


@orders_bp.route("/<int:oid>/status", methods=["POST"])
def status(oid):
    order = _get(oid)
    form = StatusForm()
    if not form.validate_on_submit():
        abort(400)
    if form.status.data == "cancelled" and not can_manage():
        flash("Only a manager can cancel an order.", "error")
        return redirect(url_for("orders.view", oid=order.id))
    if form.status.data == "cancelled" and not (form.note.data or "").strip():
        flash("Add a note saying why the order is cancelled.", "error")
        return redirect(url_for("orders.view", oid=order.id))
    order.courier = (form.courier.data or "").strip() or order.courier
    order.tracking_no = (form.tracking_no.data or "").strip() or order.tracking_no
    if form.status.data == order.status:
        if form.note.data:
            log(order, form.note.data, "note", None, current_user)
            flash("Note added.", "success")
    else:
        from ...erp.services import StockError
        try:
            set_status(order, form.status.data, current_user, (form.note.data or "").strip() or None)
        except StockError as exc:
            db.session.rollback()
            flash(f"Status not changed — {exc}", "error")
            return redirect(url_for("orders.view", oid=order.id))
        flash(f"{order.number} is now {label(order.status).lower()}.", "success")
    db.session.commit()
    return redirect(url_for("orders.view", oid=order.id))


@orders_bp.route("/<int:oid>/payments", methods=["POST"])
def add_payment(oid):
    order = _get(oid)
    form = PaymentForm()
    if order.status == "cancelled":
        flash("Can't record payments on a cancelled order.", "error")
    elif form.validate_on_submit():
        amount = money(form.amount.data)
        db.session.add(Payment(order_id=order.id, paid_on=form.paid_on.data, amount=amount, mode=form.mode.data,
                               reference=(form.reference.data or "").strip() or None,
                               note=(form.note.data or "").strip() or None, created_by_id=current_user.id))
        db.session.flush()
        db.session.refresh(order)
        order.recalculate()
        log(order, f"Payment ₹{amount:,.2f} received ({form.mode.data})", "payment", None, current_user)
        db.session.commit()
        msg = f"₹{amount:,.2f} recorded."
        if order.balance < 0:
            flash(msg + f" That's ₹{-order.balance:,.2f} more than the order total — check the amount.", "warning")
        else:
            flash(msg + (" Fully paid." if order.balance == 0 else f" Balance ₹{order.balance:,.2f}."), "success")
    else:
        flash("Enter the date and an amount above zero.", "error")
    return redirect(url_for("orders.view", oid=order.id))


@orders_bp.route("/<int:oid>/payments/<int:pid>/delete", methods=["POST"])
def delete_payment(oid, pid):
    if not can_manage():
        abort(403)
    order = _get(oid)
    p = db.session.get(Payment, pid)
    if not p or p.order_id != order.id:
        abort(404)
    amount = p.amount
    db.session.delete(p)
    db.session.flush()
    db.session.refresh(order)
    order.recalculate()
    log(order, f"Payment ₹{amount:,.2f} deleted", "payment", None, current_user)
    db.session.commit()
    flash("Payment deleted.", "success")
    return redirect(url_for("orders.view", oid=order.id))


@orders_bp.route("/<int:oid>/delete", methods=["POST"])
def delete(oid):
    if not can_manage():
        abort(403)
    order = _get(oid)
    if order.payments:
        flash("This order has payments. Cancel it instead, or delete the payments first.", "error")
        return redirect(url_for("orders.view", oid=order.id))
    if order.quote and order.quote.status == "won":
        order.quote.status = "quoted"
    # Give reserved stock back before the reservations go with the order.
    from ...erp.services import release
    for r in order.reservations:
        release(r)
    number = order.number
    db.session.delete(order)
    db.session.commit()
    flash(f"Order {number} deleted.", "success")
    return redirect(url_for("orders.index"))


@orders_bp.route("/<int:oid>/print")
def print_view(oid):
    order = _get(oid)
    biz = business()
    breakup, intra = order.tax_breakup(biz["state"])
    return render_template("sales/orders/print.html", order=order, biz=biz, breakup=breakup, intra=intra,
                           doc=request.args.get("doc", "proforma"))
