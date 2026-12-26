from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...calling.services import now
from ...extensions import db
from ...sales.models import money
from ..forms import BillForm, BillPaymentForm
from ..models import Bill, BillPayment, PurchaseOrder, Supplier, due_from
from ..services import payables
from .common import csv_response, get_or_404, need_manager, page_args, parse_date, protect

bills_bp = Blueprint("erp_bills", __name__, url_prefix="/purchasing/bills")
protect(bills_bp)


def _filtered():
    f = {"q": (request.args.get("q") or "").strip(), "status": request.args.get("status", ""),
         "supplier": request.args.get("supplier", 0, type=int),
         "start": parse_date(request.args.get("from")), "end": parse_date(request.args.get("to"))}
    stmt = db.select(Bill).join(Supplier, Bill.supplier_id == Supplier.id)
    if f["status"] == "due":
        stmt = stmt.where(Bill.paid < Bill.total)
    elif f["status"] == "overdue":
        stmt = stmt.where(Bill.paid < Bill.total, Bill.due_date < now().date())
    elif f["status"] == "paid":
        stmt = stmt.where(Bill.paid >= Bill.total)
    if f["supplier"]:
        stmt = stmt.where(Bill.supplier_id == f["supplier"])
    if f["start"]:
        stmt = stmt.where(Bill.bill_date >= f["start"])
    if f["end"]:
        stmt = stmt.where(Bill.bill_date <= f["end"])
    if f["q"]:
        like = f"%{f['q']}%"
        stmt = stmt.where(db.or_(Bill.bill_no.ilike(like), Supplier.name.ilike(like)))
    return stmt.order_by(Bill.due_date.is_(None), Bill.due_date, Bill.id.desc()) if f["status"] in ("due", "overdue") \
        else stmt.order_by(Bill.bill_date.desc(), Bill.id.desc()), f


@bills_bp.route("/")
def index():
    stmt, f = _filtered()
    pagination = db.paginate(stmt, page=request.args.get("page", 1, type=int), per_page=25, error_out=False)
    suppliers = db.session.scalars(db.select(Supplier).order_by(Supplier.name)).all()
    return render_template("erp/bills/index.html", bills=pagination.items, pagination=pagination, f=f,
                           args=page_args(), pay=payables(), suppliers=suppliers)


@bills_bp.route("/export.csv")
def export():
    stmt, _ = _filtered()
    rows = [[b.bill_no, b.bill_date, b.due_date or "", b.supplier.name, b.supplier.gstin or "", b.po.number if b.po else "",
             b.taxable, b.tax, b.other_charges, b.total, b.paid, b.balance, b.status, b.days_overdue]
            for b in db.session.scalars(stmt.limit(20000))]
    return csv_response("supplier-bills", ["Bill no", "Bill date", "Due", "Supplier", "GSTIN", "PO", "Taxable", "GST",
                                           "Other", "Total", "Paid", "Balance", "Status", "Days overdue"], rows)


@bills_bp.route("/new", methods=["GET", "POST"])
def create():
    denied = need_manager(url_for("erp_bills.index"))
    if denied:
        return denied
    form = BillForm()
    form.supplier_id.choices = [(0, "— pick a supplier —")] + [
        (s.id, s.name) for s in db.session.scalars(db.select(Supplier).order_by(Supplier.name))]
    if request.method == "GET":
        form.bill_date.data = now().date()
        form.supplier_id.data = request.args.get("supplier", 0, type=int)
    if form.validate_on_submit():
        supplier = db.session.get(Supplier, form.supplier_id.data)
        if db.session.scalar(db.select(Bill.id).filter_by(supplier_id=supplier.id, bill_no=form.bill_no.data.strip())):
            form.bill_no.errors.append(f"Bill {form.bill_no.data} from {supplier.name} is already recorded.")
        else:
            bill = Bill(supplier_id=supplier.id, bill_no=form.bill_no.data.strip(), bill_date=form.bill_date.data,
                        due_date=form.due_date.data or due_from(form.bill_date.data, supplier),
                        taxable=money(form.taxable.data), tax=money(form.tax.data),
                        other_charges=money(form.other_charges.data),
                        notes=(form.notes.data or "").strip() or None, created_by_id=current_user.id)
            bill.recalculate()
            db.session.add(bill)
            db.session.commit()
            flash(f"Bill {bill.bill_no} recorded — ₹{bill.total:,.2f}.", "success")
            return redirect(url_for("erp_bills.view", bid=bill.id))
    return render_template("erp/bills/form.html", form=form)


@bills_bp.route("/<int:bid>")
def view(bid):
    bill = get_or_404(Bill, bid)
    pform = BillPaymentForm(paid_on=now().date(), amount=bill.balance if bill.balance > 0 else None)
    return render_template("erp/bills/view.html", bill=bill, pform=pform)


@bills_bp.route("/<int:bid>/payments", methods=["POST"])
def add_payment(bid):
    bill = get_or_404(Bill, bid)
    back = url_for("erp_bills.view", bid=bill.id)
    denied = need_manager(back)
    if denied:
        return denied
    form = BillPaymentForm()
    if not form.validate_on_submit():
        flash("Enter the date and an amount above zero.", "error")
        return redirect(back)
    amount = money(form.amount.data)
    if amount > bill.balance:
        flash(f"That's more than the ₹{bill.balance:,.2f} still due on this bill.", "error")
        return redirect(back)
    bill.payments.append(BillPayment(paid_on=form.paid_on.data, amount=amount, mode=form.mode.data,
                                     reference=(form.reference.data or "").strip() or None,
                                     note=(form.note.data or "").strip() or None, created_by_id=current_user.id))
    bill.recalculate()
    db.session.commit()
    flash(f"₹{amount:,.2f} paid to {bill.supplier.name}." + (" Bill settled." if bill.balance == 0 else
                                                              f" ₹{bill.balance:,.2f} still due."), "success")
    return redirect(back)


@bills_bp.route("/<int:bid>/payments/<int:pid>/delete", methods=["POST"])
def delete_payment(bid, pid):
    bill = get_or_404(Bill, bid)
    back = url_for("erp_bills.view", bid=bill.id)
    denied = need_manager(back)
    if denied:
        return denied
    p = db.session.get(BillPayment, pid)
    if p and p.bill_id == bill.id:
        bill.payments.remove(p)
        bill.recalculate()
        db.session.commit()
        flash("Payment deleted.", "success")
    return redirect(back)


@bills_bp.route("/<int:bid>/delete", methods=["POST"])
def delete(bid):
    bill = get_or_404(Bill, bid)
    back = url_for("erp_bills.view", bid=bill.id)
    denied = need_manager(back)
    if denied:
        return denied
    if bill.payments:
        flash("Delete the payments on this bill first.", "error")
        return redirect(back)
    no = bill.bill_no
    db.session.delete(bill)
    db.session.commit()
    flash(f"Bill {no} deleted.", "success")
    return redirect(url_for("erp_bills.index"))
