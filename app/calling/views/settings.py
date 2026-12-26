import os

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ...extensions import db
from ...models import User
from .. import CALL_ROLES, SETTINGS_ROLES, guard
from ..forms import AgentForm, CliNumberForm
from ..models import CallAgent, CallEvent, CallLog, CliNumber
from ..phone import normalize, phone_key
from ..provider import is_configured, settings
from ..services import sync_customers

settings_bp = Blueprint("calling_settings", __name__, url_prefix="/calling/settings")
guard(settings_bp, SETTINGS_ROLES)


@settings_bp.route("/")
def index():
    s = settings()
    numbers = db.session.scalars(db.select(CliNumber).order_by(CliNumber.is_default.desc(), CliNumber.label)).all()
    agents = db.session.scalars(db.select(CallAgent).join(User).order_by(User.name)).all()
    events = db.session.scalars(db.select(CallEvent).order_by(CallEvent.id.desc()).limit(8)).all()
    # Behind Cloud Run / a proxy url_for(_external) says http://; CRM_PUBLIC_URL gives the real address.
    public = os.getenv("CRM_PUBLIC_URL", "").strip().rstrip("/")
    path = url_for("calling_webhook.doocti")
    webhook = (public + path if public else url_for("calling_webhook.doocti", _external=True)) \
        + "?token=" + (s["webhook_token"] or "SET-DOOCTI_WEBHOOK_TOKEN")
    return render_template(
        "calling/settings/index.html", s=s, numbers=numbers, agents=agents, events=events, webhook=webhook,
        configured=is_configured(),
    )


@settings_bp.route("/events")
def events():
    page = request.args.get("page", 1, type=int)
    pagination = db.paginate(db.select(CallEvent).order_by(CallEvent.id.desc()), page=page, per_page=25, error_out=False)
    return render_template("calling/settings/events.html", pagination=pagination, events=pagination.items)


@settings_bp.route("/sync", methods=["POST"])
def sync():
    added = sync_customers()
    flash(f"{added} new leads / enquiries / accounts imported." if added else "Everything is already imported.", "success")
    return redirect(url_for("calling_settings.index"))


# --- caller ID numbers ---------------------------------------------------------

def _save_number(n, form):
    clash = db.session.scalar(db.select(CliNumber).where(
        CliNumber.number == normalize(form.number.data), CliNumber.id != (n.id or 0)))
    if clash:
        form.number.errors.append("That number is already listed.")
        return False
    n.number = normalize(form.number.data)
    n.label = form.label.data.strip()
    n.provider_ref = (form.provider_ref.data or "").strip() or None
    n.is_default, n.is_active = form.is_default.data, form.is_active.data
    n.notes = (form.notes.data or "").strip() or None
    if n.is_default:
        db.session.execute(db.update(CliNumber).where(CliNumber.id != (n.id or 0)).values(is_default=False))
    return True


def _number_page(form, title):
    return render_template(
        "hr/form.html", form=form, title=title, subtitle="Caller ID (CLI) rented from Doocti",
        back=("Calling settings", url_for("calling_settings.index")), width=640,
        hints={"number": "Exactly as allotted by Doocti, e.g. 080 4567 8900 or +91 98xxx xxxxx.",
               "provider_ref": "Only if Doocti's API asks for a campaign / DID id ({campaign} in DOOCTI_C2C_PARAMS)."},
    )


@settings_bp.route("/numbers/new", methods=["GET", "POST"])
def new_number():
    form = CliNumberForm()
    if form.validate_on_submit():
        n = CliNumber()
        if _save_number(n, form):
            db.session.add(n)
            db.session.commit()
            flash(f"Caller ID {n.display} added.", "success")
            return redirect(url_for("calling_settings.index"))
    return _number_page(form, "New caller ID")


@settings_bp.route("/numbers/<int:nid>/edit", methods=["GET", "POST"])
def edit_number(nid):
    n = db.session.get(CliNumber, nid) or abort(404)
    form = CliNumberForm(obj=n)
    if form.validate_on_submit() and _save_number(n, form):
        db.session.commit()
        flash(f"Caller ID {n.display} saved.", "success")
        return redirect(url_for("calling_settings.index"))
    return _number_page(form, f"Edit {n.label}")


@settings_bp.route("/numbers/<int:nid>/delete", methods=["POST"])
def delete_number(nid):
    n = db.session.get(CliNumber, nid) or abort(404)
    if db.session.scalar(db.select(CallLog.id).filter_by(cli_number=n.number).limit(1)):
        n.is_active = False
        flash(f"{n.display} has call history, so it was deactivated instead of deleted.", "warning")
    else:
        db.session.delete(n)
        flash(f"{n.display} deleted.", "success")
    db.session.commit()
    return redirect(url_for("calling_settings.index"))


# --- agents (RMs) --------------------------------------------------------------

def _agent_form(form, agent=None):
    taken = set(db.session.scalars(db.select(CallAgent.user_id)))
    users = db.session.scalars(db.select(User).where(User.role.in_(CALL_ROLES)).order_by(User.name)).all()
    form.user_id.choices = [(u.id, f"{u.name} · {u.email}") for u in users if u.id not in taken or (agent and u.id == agent.user_id)]
    form.cli_id.choices = [(0, "— company default —")] + [
        (n.id, f"{n.label} · {n.display}") for n in db.session.scalars(db.select(CliNumber).filter_by(is_active=True))]


def _agent_page(form, title):
    return render_template(
        "hr/form.html", form=form, title=title, subtitle="Who can click-to-call, and which phone rings first",
        back=("Calling settings", url_for("calling_settings.index")), width=640,
        hints={"agent_number": "The RM's mobile or desk phone registered in Doocti. Doocti rings this first (leg A).",
               "provider_agent_id": "Only if Doocti identifies agents by user id / extension ({agent_id}).",
               "cli_id": "The number customers see. Leave on default to use the company default."},
    )


def _save_agent(a, form):
    if not db.session.get(User, form.user_id.data):
        form.user_id.errors.append("Pick a user.")
        return False
    a.user_id = form.user_id.data
    a.agent_number = normalize(form.agent_number.data)
    a.provider_agent_id = (form.provider_agent_id.data or "").strip() or None
    a.cli_id = form.cli_id.data or None
    a.is_active = form.is_active.data
    clash = next((x for x in db.session.scalars(db.select(CallAgent).where(CallAgent.id != (a.id or 0)))
                  if phone_key(x.agent_number) == phone_key(a.agent_number)), None)
    if clash:
        form.agent_number.errors.append(f"Already used by {clash.user.name}.")
        return False
    return True


@settings_bp.route("/agents/new", methods=["GET", "POST"])
def new_agent():
    form = AgentForm()
    _agent_form(form)
    if request.method == "GET" and request.args.get("user"):
        form.user_id.data = request.args.get("user", type=int)
        u = db.session.get(User, form.user_id.data)
        if u and u.phone:
            form.agent_number.data = u.phone
    if form.validate_on_submit():
        a = CallAgent()
        if _save_agent(a, form):
            db.session.add(a)
            db.session.commit()
            flash(f"{a.user.name} can now make calls.", "success")
            return redirect(url_for("calling_settings.index"))
    return _agent_page(form, "New calling agent")


@settings_bp.route("/agents/<int:aid>/edit", methods=["GET", "POST"])
def edit_agent(aid):
    a = db.session.get(CallAgent, aid) or abort(404)
    form = AgentForm(obj=a)
    _agent_form(form, a)
    if request.method == "GET":
        form.cli_id.data = a.cli_id or 0
    if form.validate_on_submit() and _save_agent(a, form):
        db.session.commit()
        flash(f"{a.user.name}'s calling profile saved.", "success")
        return redirect(url_for("calling_settings.index"))
    return _agent_page(form, f"Edit {a.user.name}")


@settings_bp.route("/agents/<int:aid>/delete", methods=["POST"])
def delete_agent(aid):
    a = db.session.get(CallAgent, aid) or abort(404)
    name = a.user.name
    db.session.delete(a)
    db.session.commit()
    flash(f"{name} can no longer make calls. Their customers and call history are unchanged.", "success")
    return redirect(url_for("calling_settings.index"))
