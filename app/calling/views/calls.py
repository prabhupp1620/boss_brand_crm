import csv
import io
import math
import struct
import urllib.error
import urllib.request
import wave
from datetime import datetime, time

from flask import Blueprint, Response, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from ...extensions import db
from .. import can_manage, guard
from ..forms import DispositionForm
from ..models import CALL_OUTCOMES, CALL_STATUSES, CallLog, Customer, FollowUp, fmt_duration
from ..phone import phone_key
from ..provider import is_simulator, recording_headers, settings
from ..services import end_stale, now, simulate
from . import PER_PAGE, rm_users, visible_user_ids

calls_bp = Blueprint("calling_calls", __name__, url_prefix="/calling/calls")
guard(calls_bp)


def _get_call(call_id) -> CallLog:
    call = db.session.get(CallLog, call_id) or abort(404)
    if can_manage() or call.user_id == current_user.id or (call.customer and call.customer.owner_id == current_user.id):
        return call
    abort(403)


def _parse_date(raw):
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date() if raw else None
    except ValueError:
        return None


def _filtered():
    f = {
        "q": (request.args.get("q") or "").strip(), "status": request.args.get("status", ""),
        "direction": request.args.get("direction", ""), "outcome": request.args.get("outcome", ""),
        "rm": request.args.get("rm", 0, type=int) if can_manage() else 0,
        "start": _parse_date(request.args.get("from")), "end": _parse_date(request.args.get("to")),
    }
    stmt = db.select(CallLog).outerjoin(Customer, CallLog.customer_id == Customer.id)
    ids = visible_user_ids()
    if ids is not None:
        stmt = stmt.where(db.or_(CallLog.user_id.in_(ids), Customer.owner_id.in_(ids)))
    if f["rm"]:
        stmt = stmt.where(CallLog.user_id == f["rm"])
    if f["status"] == "connected":
        stmt = stmt.where(CallLog.status == "completed")
    elif f["status"] == "not-connected":
        stmt = stmt.where(CallLog.status.in_(("no-answer", "busy", "agent-missed", "failed", "cancelled")))
    elif f["status"] in CALL_STATUSES:
        stmt = stmt.where(CallLog.status == f["status"])
    if f["direction"] in ("inbound", "outbound"):
        stmt = stmt.where(CallLog.direction == f["direction"])
    if f["outcome"] == "none":
        stmt = stmt.where(CallLog.outcome.is_(None))
    elif f["outcome"] in CALL_OUTCOMES:
        stmt = stmt.where(CallLog.outcome == f["outcome"])
    if f["start"]:
        stmt = stmt.where(CallLog.started_at >= datetime.combine(f["start"], time.min))
    if f["end"]:
        stmt = stmt.where(CallLog.started_at <= datetime.combine(f["end"], time.max))
    if f["q"]:
        like = f"%{f['q']}%"
        conds = [Customer.name.ilike(like), Customer.company.ilike(like), CallLog.provider_call_id == f["q"]]
        key = phone_key(f["q"])
        if key:
            conds.append(CallLog.customer_number.like(f"%{key[-6:]}%"))
        stmt = stmt.where(db.or_(*conds))
    return stmt.order_by(CallLog.started_at.desc()), f


@calls_bp.route("/")
def index():
    stmt, f = _filtered()
    pagination = db.paginate(stmt, page=request.args.get("page", 1, type=int), per_page=PER_PAGE, error_out=False)
    args = {k: v for k, v in request.args.items() if k != "page" and v}
    return render_template(
        "calling/calls/index.html", pagination=pagination, calls=pagination.items, f=f, args=args,
        statuses=CALL_STATUSES, outcomes=CALL_OUTCOMES, rms=rm_users() if can_manage() else [],
    )


@calls_bp.route("/export.csv")
def export():
    stmt, _ = _filtered()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Call ID", "Started", "Direction", "RM", "Customer", "Company", "Customer number", "Caller ID",
                "Status", "Outcome", "Ring+talk (s)", "Talk (s)", "Recording", "Notes", "Doocti call id"])
    for c in db.session.scalars(stmt.limit(20000)):
        w.writerow([c.id, c.started_at.strftime("%Y-%m-%d %H:%M:%S"), c.direction, c.user.name if c.user else "",
                    c.customer.name if c.customer else "", (c.customer.company if c.customer else "") or "",
                    c.customer_number or "", c.cli_number or "", c.status, c.outcome or "", c.duration_sec,
                    c.talk_sec, "yes" if c.recording_url else "", (c.notes or "").replace("\n", " "),
                    c.provider_call_id or ""])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=calls-{now():%Y%m%d-%H%M}.csv"})


@calls_bp.route("/<int:call_id>")
def view(call_id):
    call = _get_call(call_id)
    form = DispositionForm(obj=call)
    c = call.customer
    if request.method == "GET":
        if c:
            form.stage.data = c.stage
        form.close_open.data = True
    open_followups = [f for f in (c.followups if c else []) if f.status == "open"]
    return render_template(
        "calling/calls/view.html", call=call, c=c, form=form, simulator=is_simulator() and call.provider == "simulator",
        open_followups=open_followups, can_dispose=call.user_id == current_user.id or can_manage(),
    )


@calls_bp.route("/<int:call_id>/status.json")
def status(call_id):
    call = _get_call(call_id)
    elapsed = int((now() - call.started_at).total_seconds())
    return jsonify(status=call.status, label=call.status_label, final=call.is_final,
                   talk=fmt_duration(call.talk_sec), elapsed=elapsed, error=call.error)


@calls_bp.route("/<int:call_id>/dispose", methods=["POST"])
def dispose(call_id):
    call = _get_call(call_id)
    if not (call.user_id == current_user.id or can_manage()):
        abort(403)
    form = DispositionForm()
    if not form.validate_on_submit():
        flash("Pick a call outcome before saving.", "error")
        return redirect(url_for("calling_calls.view", call_id=call.id))
    call.outcome = form.outcome.data
    call.notes = (form.notes.data or "").strip() or None
    call.disposed_at = now()
    c = call.customer
    if c:
        c.stage = form.stage.data
        if form.outcome.data == "converted" and c.stage in ("new", "contacted", "interested", "quoted"):
            c.stage = "won"
        if form.close_open.data:
            for f in c.open_followups:
                f.status, f.done_at = "done", now()
        if form.followup_at.data:
            if form.followup_at.data <= now():
                flash("The follow-up time was in the past, so it wasn't scheduled.", "warning")
            else:
                db.session.add(FollowUp(
                    customer_id=c.id, user_id=c.owner_id or current_user.id, due_at=form.followup_at.data,
                    kind="callback", note=(form.followup_note.data or "").strip() or None, call_id=call.id,
                    created_by_id=current_user.id,
                ))
    db.session.commit()
    flash("Call outcome saved.", "success")
    if c and request.form.get("then") == "queue":
        return redirect(url_for("calling_queue.index"))
    return redirect(url_for("calling_customers.view", customer_id=c.id) if c else url_for("calling_calls.index"))


@calls_bp.route("/<int:call_id>/simulate", methods=["POST"])
def do_simulate(call_id):
    call = _get_call(call_id)
    result = request.form.get("result", "")
    if not (is_simulator() and call.provider == "simulator") or result not in (
            "in-progress", "completed", "no-answer", "busy", "agent-missed", "failed"):
        abort(400)
    simulate(call, result)
    return redirect(url_for("calling_calls.view", call_id=call.id))


@calls_bp.route("/<int:call_id>/end", methods=["POST"])
def end(call_id):
    call = _get_call(call_id)
    if not call.is_final:
        end_stale(call)
        flash("Call marked as ended.", "success")
    return redirect(url_for("calling_calls.view", call_id=call.id))


def _demo_wav(seconds):
    """A quiet two-tone beep so the simulator's recordings have something to play."""
    rate, buf = 8000, io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(int(rate * min(max(seconds, 2), 8))):
            t = i / rate
            on = (t % 2) < 0.25
            sample = int(2500 * math.sin(2 * math.pi * (440 if (t % 4) < 2 else 660) * t)) if on else 0
            frames += struct.pack("<h", sample)
        w.writeframes(bytes(frames))
    return buf.getvalue()


@calls_bp.route("/<int:call_id>/recording")
def recording(call_id):
    call = _get_call(call_id)
    url = call.recording_url or abort(404)
    if url.startswith("sim:"):
        return Response(_demo_wav(call.talk_sec or 4), mimetype="audio/wav")
    if not url.startswith(("http://", "https://")):
        abort(404)
    if not settings()["recording_proxy"]:
        return redirect(url)
    # Stream through the CRM so the Doocti link (and token) never reaches the browser.
    req = urllib.request.Request(url, headers={**recording_headers(), "User-Agent": "BossBrandCRM/1.0"})
    try:
        upstream = urllib.request.urlopen(req, timeout=20)
    except (urllib.error.URLError, OSError):
        flash("Couldn't fetch the recording from Doocti. It may not be ready yet — try again in a minute.", "error")
        return redirect(url_for("calling_calls.view", call_id=call.id))
    mimetype = upstream.headers.get("Content-Type", "audio/mpeg")

    def stream():
        with upstream:
            while chunk := upstream.read(64 * 1024):
                yield chunk

    headers = {"Content-Disposition": f'inline; filename="call-{call.id}.mp3"'}
    if upstream.headers.get("Content-Length"):
        headers["Content-Length"] = upstream.headers["Content-Length"]
    return Response(stream(), mimetype=mimetype, headers=headers)
