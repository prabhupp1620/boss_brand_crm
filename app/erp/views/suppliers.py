from flask import Blueprint, flash, redirect, render_template, request, url_for

from ...extensions import db
from ..forms import SupplierForm
from ..models import SUPPLIER_CATEGORIES, Bill, Item, PurchaseOrder, Supplier
from ..services import supplier_balance
from .common import csv_response, get_or_404, need_manager, page_args, protect

suppliers_bp = Blueprint("erp_suppliers", __name__, url_prefix="/purchasing/suppliers")
protect(suppliers_bp)

FIELDS = ("name", "category", "contact_person", "phone", "email", "gstin", "pan", "address", "city", "state",
          "pincode", "bank_name", "bank_account", "bank_ifsc", "notes")


def _filtered():
    f = {"q": (request.args.get("q") or "").strip(), "category": request.args.get("category", ""),
         "show": request.args.get("show", "")}
    stmt = db.select(Supplier).where(Supplier.is_active.is_(f["show"] != "inactive"))
    if f["category"] in SUPPLIER_CATEGORIES:
        stmt = stmt.where(Supplier.category == f["category"])
    if f["q"]:
        like = f"%{f['q']}%"
        stmt = stmt.where(db.or_(Supplier.name.ilike(like), Supplier.contact_person.ilike(like),
                                 Supplier.phone.ilike(like), Supplier.gstin.ilike(like), Supplier.city.ilike(like)))
    return stmt.order_by(Supplier.name), f


@suppliers_bp.route("/")
def index():
    stmt, f = _filtered()
    pagination = db.paginate(stmt, page=request.args.get("page", 1, type=int), per_page=30, error_out=False)
    ids = [s.id for s in pagination.items]
    balances = dict(db.session.execute(db.select(Bill.supplier_id, db.func.sum(Bill.total - Bill.paid))
                                       .where(Bill.supplier_id.in_(ids or [0])).group_by(Bill.supplier_id)).all())
    open_pos = dict(db.session.execute(db.select(PurchaseOrder.supplier_id, db.func.count(PurchaseOrder.id))
                                       .where(PurchaseOrder.supplier_id.in_(ids or [0]),
                                              PurchaseOrder.status.in_(("sent", "partial")))
                                       .group_by(PurchaseOrder.supplier_id)).all())
    return render_template("erp/suppliers/index.html", suppliers=pagination.items, pagination=pagination, f=f,
                           args=page_args(), balances=balances, open_pos=open_pos, categories=SUPPLIER_CATEGORIES)


@suppliers_bp.route("/export.csv")
def export():
    stmt, _ = _filtered()
    rows = [[s.name, s.category, s.contact_person or "", s.phone or "", s.email or "", s.gstin or "", s.city or "",
             s.state or "", s.payment_terms_days, supplier_balance(s.id)] for s in db.session.scalars(stmt)]
    return csv_response("suppliers", ["Supplier", "Category", "Contact", "Phone", "Email", "GSTIN", "City", "State",
                                      "Terms (days)", "Payable"], rows)


def _apply(s, form):
    for f in FIELDS:
        value = getattr(form, f).data
        setattr(s, f, (value.strip() if isinstance(value, str) else value) or None)
    s.name = s.name or ""
    s.category = form.category.data
    s.bank_ifsc = s.bank_ifsc.upper() if s.bank_ifsc else None
    s.payment_terms_days = form.payment_terms_days.data
    s.is_active = form.is_active.data


@suppliers_bp.route("/new", methods=["GET", "POST"])
def create():
    form = SupplierForm()
    if form.validate_on_submit():
        s = Supplier()
        _apply(s, form)
        db.session.add(s)
        db.session.commit()
        flash(f"Supplier {s.name} added.", "success")
        return redirect(url_for("erp_suppliers.view", sid=s.id))
    return render_template("erp/suppliers/form.html", form=form, supplier=None)


@suppliers_bp.route("/<int:sid>/edit", methods=["GET", "POST"])
def edit(sid):
    s = get_or_404(Supplier, sid)
    form = SupplierForm(obj=s)
    if form.validate_on_submit():
        _apply(s, form)
        db.session.commit()
        flash(f"Supplier {s.name} saved.", "success")
        return redirect(url_for("erp_suppliers.view", sid=s.id))
    return render_template("erp/suppliers/form.html", form=form, supplier=s)


@suppliers_bp.route("/<int:sid>")
def view(sid):
    s = get_or_404(Supplier, sid)
    items = db.session.scalars(db.select(Item).filter_by(supplier_id=s.id).order_by(Item.sku)).all()
    pos = db.session.scalars(db.select(PurchaseOrder).filter_by(supplier_id=s.id)
                             .order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc()).limit(25)).all()
    bills = db.session.scalars(db.select(Bill).filter_by(supplier_id=s.id).order_by(Bill.bill_date.desc()).limit(25)).all()
    spend = db.session.scalar(db.select(db.func.coalesce(db.func.sum(PurchaseOrder.total), 0))
                              .where(PurchaseOrder.supplier_id == s.id, PurchaseOrder.status != "cancelled",
                                     PurchaseOrder.status != "draft"))
    return render_template("erp/suppliers/view.html", supplier=s, items=items, pos=pos, bills=bills,
                           balance=supplier_balance(s.id), spend=spend,
                           overdue=sum((b.balance for b in bills if b.is_overdue), 0))


@suppliers_bp.route("/<int:sid>/delete", methods=["POST"])
def delete(sid):
    s = get_or_404(Supplier, sid)
    back = url_for("erp_suppliers.view", sid=s.id)
    denied = need_manager(back)
    if denied:
        return denied
    if db.session.scalar(db.select(PurchaseOrder.id).filter_by(supplier_id=s.id).limit(1)) or \
            db.session.scalar(db.select(Bill.id).filter_by(supplier_id=s.id).limit(1)):
        flash("This supplier has purchase orders or bills. Mark them inactive instead.", "error")
        return redirect(back)
    name = s.name
    db.session.delete(s)
    db.session.commit()
    flash(f"Supplier {name} deleted.", "success")
    return redirect(url_for("erp_suppliers.index"))
