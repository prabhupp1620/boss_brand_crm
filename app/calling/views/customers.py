from datetime import timedelta

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ...extensions import db
from ...models import ContactRequest, QuoteRequest
from .. import can_manage, guard
from ..forms import CustomerForm, FollowUpForm
from ..models import CUSTOMER_STAGES, CallLog, CliNumber, Customer, CustomerSource, FollowUp
from ..phone import normalize, phone_key
from ..provider import is_simulator
from ..services import (
    active_call, agent_for, assign, claim, customer_records, now, start_call, sync_customers,
)
from . import PER_PAGE, can_work, get_customer, is_owner, rm_users, safe_next

customers_bp = Blueprint("calling_customers", __name__, url_prefix="/calling")
guard(customers_bp)


def _search(stmt, q):
    if q:
        like = f"%{q}%"
        key = phone_key(q)
        conds = [Customer.name.ilike(like), Customer.company.ilike(like), Customer.email.ilike(like)]
        if key and len(q.replace(" ", "")) >= 4:
            conds.append(Customer.phone_key.like(f"%{key[-6:]}%"))
        stmt = stmt.where(db.or_(*conds))
    return stmt


def _source_summaries(customers):
    """For each customer: their leads/enquiries in one query each, newest first."""
    ids = [c.id for c in customers]
    if not ids:
        return {}
    rows = db.session.scalars(db.select(CustomerSource).where(CustomerSource.customer_id.in_(ids))).all()
    lead_ids = [r.source_id for r in rows if r.kind == "lead"]
    enq_ids = [r.source_id for r in rows if r.kind == "enquiry"]
    leads = {q.id: q for q in db.session.scalars(db.select(QuoteRequest).where(QuoteRequest.id.in_(lead_ids)))} if lead_ids else {}
    enqs = {e.id: e for e in db.session.scalars(db.select(ContactRequest).where(ContactRequest.id.in_(enq_ids)))} if enq_ids else {}
    out = {i: {"leads": [], "enquiries": [], "account": False} for i in ids}
    for r in rows:
        if r.kind == "lead" and r.source_id in leads:
            out[r.customer_id]["leads"].append(leads[r.source_id])
        elif r.kind == "enquiry" and r.source_id in enqs:
            out[r.customer_id]["enquiries"].append(enqs[r.source_id])
        elif r.kind == "account":
            out[r.customer_id]["account"] = True
    for v in out.values():
        v["leads"].sort(key=lambda x: x.created_at, reverse=True)
        v["enquiries"].sort(key=lambda x: x.created_at, reverse=True)
    return out


@customers_bp.route("/claim")
def board():
    sync_customers()
    q = (request.args.get("q") or "").strip()
    source = request.args.get("source", "")
    stmt = db.select(Customer).where(Customer.owner_id.is_(None), Customer.stage != "do-not-call")
    if source in ("lead", "enquiry", "account", "inbound", "manual", "demo"):
        stmt = stmt.where(Customer.source == source)
    stmt = _search(stmt, q).order_by(db.func.coalesce(Customer.last_enquiry_at, Customer.first_seen_at).desc())
    pagination = db.paginate(stmt, page=request.args.get("page", 1, type=int), per_page=PER_PAGE, error_out=False)
    mine = db.session.scalar(db.select(db.func.count(Customer.id)).filter_by(owner_id=current_user.id)) or 0
    return render_template(
        "calling/board.html", pagination=pagination, customers=pagination.items, q=q, source=source,
        summaries=_source_summaries(pagination.items), rms=rm_users() if can_manage() else [], mine=mine,
        today=now(),
    )


@customers_bp.route("/customers/<int:customer_id>/claim", methods=["POST"])
def do_claim(customer_id):
    c = get_customer(customer_id)
    if claim(c, current_user):
        flash(f"{c.name} is now yours. Their full number and call button are unlocked.", "success")
        return redirect(url_for("calling_customers.view", customer_id=c.id))
    owner = c.owner.name if c.owner else "someone else"
    flash(f"Too late — {owner} claimed {c.name} first.", "warning")
    return redirect(safe_next(url_for("calling_customers.board")))


@customers_bp.route("/customers/<int:customer_id>/assign", methods=["POST"])
def do_assign(customer_id):
    if not can_manage():
        abort(403)
    c = get_customer(customer_id)
    user_id = request.form.get("owner_id", 0, type=int) or None
    if user_id and user_id not in {u.id for u in rm_users()}:
        abort(400)
    assign(c, user_id)
    flash(f"{c.name} assigned to {c.owner.name}." if c.owner else f"{c.name} is unassigned and back on the claim board.", "success")
    return redirect(safe_next(url_for("calling_customers.view", customer_id=c.id)))


@customers_bp.route("/customers/<int:customer_id>/release", methods=["POST"])
def release(customer_id):
    c = get_customer(customer_id, work=True)
    assign(c, None)
    flash(f"{c.name} released back to the claim board.", "success")
    return redirect(url_for("calling_customers.index"))


@customers_bp.route("/customers")
def index():
    q = (request.args.get("q") or "").strip()
    stage = request.args.get("stage", "")
    scope = request.args.get("scope") or ("all" if can_manage() else "mine")
    owner = request.args.get("owner", 0, type=int)
    if scope == "all" and not can_manage():
        scope = "mine"

    stmt = db.select(Customer)
    if scope == "mine":
        stmt = stmt.where(Customer.owner_id == current_user.id)
    elif owner:
        stmt = stmt.where(Customer.owner_id == owner)
    else:
        stmt = stmt.where(Customer.owner_id.isnot(None))
    if stage in CUSTOMER_STAGES:
        stmt = stmt.where(Customer.stage == stage)
    stmt = _search(stmt, q)

    counts = dict(db.session.execute(
        db.select(Customer.stage, db.func.count(Customer.id))
        .where(Customer.owner_id == current_user.id if scope == "mine" else Customer.owner_id.isnot(None))
        .group_by(Customer.stage)
    ).all())
    pagination = db.paginate(
        stmt.order_by(Customer.has_new_enquiry.desc(), db.func.coalesce(Customer.last_call_at, Customer.claimed_at).desc()),
        page=request.args.get("page", 1, type=int), per_page=PER_PAGE, error_out=False,
    )
    return render_template(
        "calling/customers/index.html", pagination=pagination, customers=pagination.items, q=q, stage=stage,
        scope=scope, owner=owner, stages=CUSTOMER_STAGES, counts=counts, rms=rm_users() if can_manage() else [],
        today=now(),
    )


@customers_bp.route("/customers/<int:customer_id>")
def view(customer_id):
    c = get_customer(customer_id)
    quotes, enquiries, accounts = customer_records(c)
    calls = db.session.scalars(
        db.select(CallLog).filter_by(customer_id=c.id).order_by(CallLog.started_at.desc()).limit(50)
    ).all()
    followups = db.session.scalars(
        db.select(FollowUp).filter_by(customer_id=c.id).order_by(FollowUp.status != "open", FollowUp.due_at.desc())
    ).all()
    full = can_work(c)
    agent = agent_for(current_user)
    numbers = db.session.scalars(db.select(CliNumber).filter_by(is_active=True).order_by(CliNumber.is_default.desc(), CliNumber.label)).all()
    fform = FollowUpForm()
    if not fform.due_at.data:
        fform.due_at.data = now().replace(minute=0) + timedelta(hours=2)
    from ...sales.models import Order
    orders = db.session.scalars(db.select(Order).filter_by(customer_id=c.id).order_by(Order.order_date.desc())).all()
    ordered = {o.quote_request_id for o in orders if o.quote_request_id}
    connected = [x for x in calls if x.is_connected]
    return render_template(
        "calling/customers/view.html", c=c, quotes=quotes, enquiries=enquiries, accounts=accounts, calls=calls,
        followups=followups, full=full, orders=orders, ordered=ordered, owner=is_owner(c), agent=agent, numbers=numbers, fform=fform,
        busy=active_call(current_user), rms=rm_users() if can_manage() else [], simulator=is_simulator(),
        stats={"calls": len(calls), "connected": len(connected), "talk": sum(x.talk_sec or 0 for x in connected),
               "won": sum(1 for x in quotes if x.status == "won"),
               "quoted": sum(x.quoted_total or 0 for x in quotes if x.quoted_total is not None)},
        today=now(),
    )


def _apply(c, form):
    c.name = form.name.data.strip()
    c.company = (form.company.data or "").strip() or None
    if form.phone.data:
        key = phone_key(form.phone.data)
        clash = db.session.scalar(db.select(Customer).where(Customer.phone_key == key, Customer.id != (c.id or 0)))
        if clash:
            return f"That number already belongs to {clash.name}."
        c.phone, c.phone_key = normalize(form.phone.data), key
    else:
        c.phone = c.phone_key = None
    c.email = (form.email.data or "").strip().lower() or None
    for attr in ("city", "state", "language"):
        setattr(c, attr, (getattr(form, attr).data or "").strip() or None)
    c.stage = form.stage.data
    c.notes = (form.notes.data or "").strip() or None
    return None


@customers_bp.route("/customers/new", methods=["GET", "POST"])
def create():
    form = CustomerForm()
    if form.validate_on_submit():
        c = Customer(source="manual", owner_id=current_user.id, claimed_at=now(), first_seen_at=now())
        error = _apply(c, form)
        if error:
            form.phone.errors.append(error)
        else:
            db.session.add(c)
            db.session.commit()
            flash(f"{c.name} added and assigned to you.", "success")
            return redirect(url_for("calling_customers.view", customer_id=c.id))
    return render_template(
        "hr/form.html", form=form, title="New customer", subtitle="Someone who called or was referred",
        back=("Customers", url_for("calling_customers.index")), full=("notes",),
    )


@customers_bp.route("/customers/<int:customer_id>/edit", methods=["GET", "POST"])
def edit(customer_id):
    c = get_customer(customer_id, work=True)
    form = CustomerForm(obj=c)
    if request.method == "GET":
        form.phone.data = c.phone_display
    if form.validate_on_submit():
        error = _apply(c, form)
        if error:
            form.phone.errors.append(error)
        else:
            db.session.commit()
            flash(f"{c.name} updated.", "success")
            return redirect(url_for("calling_customers.view", customer_id=c.id))
    return render_template(
        "hr/form.html", form=form, title=f"Edit {c.name}", subtitle="Customer details",
        back=(c.name, url_for("calling_customers.view", customer_id=c.id)), full=("notes",),
    )


@customers_bp.route("/customers/<int:customer_id>/call", methods=["POST"])
def call(customer_id):
    c = get_customer(customer_id, work=True)
    cli = db.session.get(CliNumber, request.form.get("cli_id", 0, type=int) or 0)
    if cli and not cli.is_active:
        cli = None
    call_row, error = start_call(c, current_user, cli)
    if error:
        flash(error, "error")
        if call_row is None:
            return redirect(url_for("calling_customers.view", customer_id=c.id))
    else:
        flash(f"Calling… your phone ({call_row.agent_number}) rings first. Pick up and you'll be connected to {c.name}.", "success")
    return redirect(url_for("calling_calls.view", call_id=call_row.id))


@customers_bp.route("/customers/<int:customer_id>/followups", methods=["POST"])
def add_followup(customer_id):
    c = get_customer(customer_id, work=True)
    form = FollowUpForm()
    if form.validate_on_submit():
        db.session.add(FollowUp(
            customer_id=c.id, user_id=c.owner_id or current_user.id, kind=form.kind.data, due_at=form.due_at.data,
            note=(form.note.data or "").strip() or None, created_by_id=current_user.id,
        ))
        db.session.commit()
        flash(f"Follow-up set for {form.due_at.data:%d %b, %I:%M %p}.", "success")
    else:
        flash("Pick a date and time for the follow-up.", "error")
    return redirect(safe_next(url_for("calling_customers.view", customer_id=c.id)))


@customers_bp.route("/customers/<int:customer_id>/dnc", methods=["POST"])
def toggle_dnc(customer_id):
    c = get_customer(customer_id, work=True)
    if c.stage == "do-not-call":
        c.stage = "contacted" if c.last_call_at else "new"
        flash(f"{c.name} can be called again.", "success")
    else:
        c.stage = "do-not-call"
        for f in c.open_followups:
            f.status = "cancelled"
        flash(f"{c.name} marked Do not call. Open follow-ups were cancelled.", "success")
    db.session.commit()
    return redirect(url_for("calling_customers.view", customer_id=c.id))


@customers_bp.route("/customers/<int:customer_id>/delete", methods=["POST"])
def delete(customer_id):
    if not can_manage():
        abort(403)
    c = get_customer(customer_id)
    if c.source in ("lead", "enquiry", "account"):
        flash("Customers created from website leads, enquiries or accounts can't be deleted — mark them Lost or Do not call.", "error")
        return redirect(url_for("calling_customers.view", customer_id=c.id))
    name = c.name
    db.session.delete(c)
    db.session.commit()
    flash(f"{name} deleted. Their call history is kept in the call log.", "success")
    return redirect(url_for("calling_customers.index"))

