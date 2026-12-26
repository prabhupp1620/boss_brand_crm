from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...calling import can_manage, guard
from ...calling.models import CallLog, Customer, CustomerSource
from ...extensions import db
from ...models import QuoteRequest
from ..forms import CompanyForm
from ..models import COMPANY_STATUSES, Company, Order, money
from ..services import company_key, company_stats, rm_users, sync_companies

companies_bp = Blueprint("companies", __name__, url_prefix="/companies")
guard(companies_bp)

PER_PAGE = 20


def _get(cid) -> Company:
    return db.session.get(Company, cid) or abort(404)


@companies_bp.route("/")
def index():
    sync_companies()
    q = (request.args.get("q") or "").strip()
    status = request.args.get("status", "")
    owner = request.args.get("owner", 0, type=int)
    stmt = db.select(Company)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(db.or_(Company.name.ilike(like), Company.legal_name.ilike(like), Company.gstin.ilike(like),
                                 Company.city.ilike(like), Company.industry.ilike(like)))
    if status in COMPANY_STATUSES:
        stmt = stmt.where(Company.status == status)
    if owner:
        stmt = stmt.where(Company.owner_id == owner)
    counts = dict(db.session.execute(db.select(Company.status, db.func.count(Company.id)).group_by(Company.status)).all())
    pagination = db.paginate(stmt.order_by(Company.status == "inactive", Company.name),
                             page=request.args.get("page", 1, type=int), per_page=PER_PAGE, error_out=False)
    stats = company_stats([c.id for c in pagination.items]) if pagination.items else {}
    return render_template("sales/companies/index.html", pagination=pagination, companies=pagination.items,
                           stats=stats, q=q, status=status, owner=owner, counts=counts, statuses=COMPANY_STATUSES,
                           rms=rm_users())


def _form(company=None):
    form = CompanyForm(obj=company)
    form.owner_id.choices = [(0, "— none —")] + [(u.id, u.name) for u in rm_users()]
    if request.method == "GET" and company:
        form.owner_id.data = company.owner_id or 0
    return form


def _save(company, form):
    key = company_key(form.name.data)
    if not key:
        form.name.errors.append("Enter a real company name.")
        return False
    clash = db.session.scalar(db.select(Company).where(Company.name_key == key, Company.id != (company.id or 0)))
    if clash:
        form.name.errors.append(f"Looks like “{clash.name}” already exists.")
        return False
    company.name, company.name_key = form.name.data.strip(), key
    for f in ("legal_name", "industry", "gstin", "pan", "website", "email", "phone", "address", "city", "state",
              "pincode", "notes"):
        setattr(company, f, (getattr(form, f).data or "").strip() or None)
    company.status = form.status.data
    company.owner_id = form.owner_id.data or None
    return True


@companies_bp.route("/new", methods=["GET", "POST"])
def create():
    form = _form()
    if request.method == "GET":
        form.owner_id.data = current_user.id
    if form.validate_on_submit():
        company = Company(source="manual")
        if _save(company, form):
            db.session.add(company)
            db.session.commit()
            flash(f"{company.name} added.", "success")
            return redirect(url_for("companies.view", cid=company.id))
    return _page(form, "New company", url_for("companies.index"))


def _page(form, title, back_url):
    return render_template(
        "hr/form.html", form=form, title=title, subtitle="Client business details used on orders and proformas",
        back=("Companies", back_url), full=("address", "notes"),
        sections=(("Company", None, ("name", "legal_name", "industry", "status", "owner_id")),
                  ("Tax & contact", "Printed on proformas", ("gstin", "pan", "email", "phone", "website")),
                  ("Billing address", None, ("address", "city", "state", "pincode")),
                  ("Notes", None, ("notes",))),
    )


@companies_bp.route("/<int:cid>/edit", methods=["GET", "POST"])
def edit(cid):
    company = _get(cid)
    form = _form(company)
    if form.validate_on_submit() and _save(company, form):
        db.session.commit()
        flash(f"{company.name} saved.", "success")
        return redirect(url_for("companies.view", cid=company.id))
    return _page(form, f"Edit {company.name}", url_for("companies.view", cid=company.id))


@companies_bp.route("/<int:cid>")
def view(cid):
    company = _get(cid)
    contacts = company.contacts
    ids = [c.id for c in contacts]
    orders = db.session.scalars(db.select(Order).filter_by(company_id=company.id).order_by(Order.order_date.desc())).all()
    lead_ids = list(db.session.scalars(db.select(CustomerSource.source_id).where(
        CustomerSource.kind == "lead", CustomerSource.customer_id.in_(ids)))) if ids else []
    quotes = db.session.scalars(db.select(QuoteRequest).where(QuoteRequest.id.in_(lead_ids))
                                .order_by(QuoteRequest.created_at.desc())).all() if lead_ids else []
    ordered = {o.quote_request_id for o in orders if o.quote_request_id}
    calls = db.session.scalars(db.select(CallLog).where(CallLog.customer_id.in_(ids))
                               .order_by(CallLog.started_at.desc()).limit(12)).all() if ids else []
    live = [o for o in orders if o.status != "cancelled"]
    stats = {"revenue": sum((money(o.total) for o in live), money(0)),
             "paid": sum((money(o.paid) for o in live), money(0)),
             "open": sum(1 for o in live if o.is_open)}
    stats["balance"] = stats["revenue"] - stats["paid"]
    linkable = db.session.scalars(db.select(Customer).where(Customer.company_id.is_(None)).order_by(Customer.name).limit(500)).all()
    return render_template("sales/companies/view.html", company=company, contacts=contacts, orders=orders,
                           quotes=quotes, ordered=ordered, calls=calls, stats=stats, linkable=linkable)


@companies_bp.route("/<int:cid>/contacts", methods=["POST"])
def link_contact(cid):
    company = _get(cid)
    c = db.session.get(Customer, request.form.get("customer_id", 0, type=int)) or abort(404)
    c.company_id = company.id
    c.company = c.company or company.name
    db.session.commit()
    flash(f"{c.name} linked to {company.name}.", "success")
    return redirect(url_for("companies.view", cid=company.id))


@companies_bp.route("/<int:cid>/contacts/<int:customer_id>/unlink", methods=["POST"])
def unlink_contact(cid, customer_id):
    company = _get(cid)
    c = db.session.get(Customer, customer_id) or abort(404)
    if c.company_id == company.id:
        c.company_id = None
        c.company = None  # stops the next import from linking them straight back
        db.session.commit()
        flash(f"{c.name} unlinked from {company.name}.", "success")
    return redirect(url_for("companies.view", cid=company.id))


@companies_bp.route("/<int:cid>/delete", methods=["POST"])
def delete(cid):
    if not can_manage():
        abort(403)
    company = _get(cid)
    if company.orders:
        flash(f"{company.name} has orders, so it can't be deleted. Set it to Inactive instead.", "error")
        return redirect(url_for("companies.view", cid=company.id))
    for c in company.contacts:
        c.company_id = None
        c.company = None
    name = company.name
    db.session.delete(company)
    db.session.commit()
    flash(f"{name} deleted. Its contacts are kept.", "success")
    return redirect(url_for("companies.index"))
