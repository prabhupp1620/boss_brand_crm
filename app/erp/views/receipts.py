from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...calling.services import now
from ...extensions import db
from ..forms import BillFromReceiptForm, ReceiveForm
from ..models import PO_OPEN, PurchaseOrder, Receipt, Supplier, qty
from ..services import StockError, active_warehouses, bill_from_receipt, receive
from .common import get_or_404, need_manager, page_args, protect

receipts_bp = Blueprint("erp_receipts", __name__, url_prefix="/purchasing/receipts")
protect(receipts_bp)


@receipts_bp.route("/")
def index():
    f = {"q": (request.args.get("q") or "").strip(), "billed": request.args.get("billed", "")}
    stmt = db.select(Receipt).join(Supplier, Receipt.supplier_id == Supplier.id).join(
        PurchaseOrder, Receipt.po_id == PurchaseOrder.id)
    if f["q"]:
        like = f"%{f['q']}%"
        stmt = stmt.where(db.or_(Receipt.number.ilike(like), PurchaseOrder.number.ilike(like), Supplier.name.ilike(like),
                                 Receipt.supplier_invoice_no.ilike(like)))
    pagination = db.paginate(stmt.order_by(Receipt.received_on.desc(), Receipt.id.desc()),
                             page=request.args.get("page", 1, type=int), per_page=25, error_out=False)
    receipts = pagination.items
    if f["billed"] == "no":
        receipts = [r for r in receipts if not r.bill]
    awaiting = db.session.scalars(db.select(PurchaseOrder).where(PurchaseOrder.status.in_(PO_OPEN))
                                  .order_by(PurchaseOrder.expected_date)).all()
    return render_template("erp/receipts/index.html", receipts=receipts, pagination=pagination, f=f,
                           args=page_args(), awaiting=awaiting)


@receipts_bp.route("/new/<int:po_id>", methods=["GET", "POST"])
def create(po_id):
    po = get_or_404(PurchaseOrder, po_id)
    if po.status not in PO_OPEN:
        flash("Mark the PO as sent first — then goods can be received against it." if po.status == "draft"
              else f"{po.number} is {po.status_label.lower()}; nothing more to receive.", "error")
        return redirect(url_for("erp_pos.view", po_id=po.id))
    form = ReceiveForm()
    form.warehouse_id.choices = [(w.id, f"{w.code} · {w.name}") for w in active_warehouses()]
    if request.method == "GET":
        form.received_on.data = now().date()
        form.warehouse_id.data = po.warehouse_id
    if form.validate_on_submit():
        rows = []
        try:
            for line in po.lines:
                rows.append((line, qty(request.form.get(f"accept_{line.id}") or 0),
                             qty(request.form.get(f"reject_{line.id}") or 0)))
            grn = receive(po, rows, form.received_on.data, form.warehouse_id.data, current_user,
                          form.supplier_invoice_no.data, form.note.data)
        except (StockError, ArithmeticError, ValueError) as exc:
            db.session.rollback()
            flash(str(exc) if isinstance(exc, StockError) else "Quantities must be numbers.", "error")
        else:
            db.session.commit()
            flash(f"{grn.number} posted — stock updated. {po.number} is now {po.status_label.lower()}.", "success")
            return redirect(url_for("erp_receipts.view", rid=grn.id))
    return render_template("erp/receipts/form.html", po=po, form=form)


@receipts_bp.route("/<int:rid>", methods=["GET", "POST"])
def view(rid):
    grn = get_or_404(Receipt, rid)
    bform = BillFromReceiptForm()
    if request.method == "GET":
        bform.bill_date.data = now().date()
        bform.bill_no.data = grn.supplier_invoice_no
    if request.method == "POST":
        denied = need_manager(url_for("erp_receipts.view", rid=grn.id))
        if denied:
            return denied
        if bform.validate_on_submit():
            try:
                bill = bill_from_receipt(grn, bform.bill_no.data, bform.bill_date.data, current_user,
                                         bform.other_charges.data or 0)
            except StockError as exc:
                db.session.rollback()
                flash(str(exc), "error")
            else:
                db.session.commit()
                flash(f"Bill {bill.bill_no} recorded — ₹{bill.total:,.2f} due {bill.due_date:%d %b %Y}.", "success")
                return redirect(url_for("erp_bills.view", bid=bill.id))
    return render_template("erp/receipts/view.html", grn=grn, bform=bform)
