"""Business rules for claiming customers, placing calls, follow-ups and the queue."""
import json
import os
import secrets
from datetime import date, datetime, time, timedelta, timezone

from ..extensions import db
from ..models import ContactRequest, QuoteRequest, User
from . import provider
from .models import (
    FINAL_STATUSES, OPEN_STAGES, CallAgent, CallEvent, CallLog, CliNumber, Customer, CustomerSource, FollowUp,
)
from .phone import normalize, phone_key

IST = timezone(timedelta(hours=5, minutes=30))


def now() -> datetime:
    """Local wall-clock time (IST by default) as a naive datetime — servers run in UTC."""
    tz_name = os.getenv("CALL_TIMEZONE", "Asia/Kolkata")
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(tz_name)
    except Exception:  # tzdata missing on slim images
        tz = IST
    return datetime.now(tz).replace(tzinfo=None, microsecond=0)


def new_ref() -> str:
    return "c" + secrets.token_hex(8)


# --------------------------------------------------------------------------- customers

def _find_customer(phone, email):
    key = phone_key(phone)
    if key:
        c = db.session.scalar(db.select(Customer).filter_by(phone_key=key))
        if c:
            return c
    if email:
        return db.session.scalar(
            db.select(Customer).where(Customer.email == email.strip().lower()).order_by(Customer.id)
        )
    return None


def _upsert(kind, source_id, *, name, phone, email, company=None, city=None, state=None, language=None, seen_at=None):
    customer = _find_customer(phone, email)
    created = customer is None
    if created:
        customer = Customer(
            name=(name or "").strip() or (email or phone or "Unknown"), source=kind,
            first_seen_at=seen_at or now(),
        )
        db.session.add(customer)
    # Fill gaps only — never overwrite what an RM has corrected.
    if not customer.phone and phone_key(phone):
        customer.phone, customer.phone_key = normalize(phone), phone_key(phone)
    for attr, value in (("email", (email or "").strip().lower() or None), ("company", company),
                        ("city", city), ("state", state), ("language", language)):
        if value and not getattr(customer, attr):
            setattr(customer, attr, value)
    if seen_at and (not customer.last_enquiry_at or seen_at > customer.last_enquiry_at):
        customer.last_enquiry_at = seen_at
    if not created and customer.owner_id and kind in ("lead", "enquiry"):
        customer.has_new_enquiry = True
    db.session.flush()
    db.session.add(CustomerSource(customer_id=customer.id, kind=kind, source_id=source_id, seen_at=seen_at))
    db.session.flush()
    return customer


def _unlinked(model, kind):
    linked = db.select(CustomerSource.source_id).where(CustomerSource.kind == kind)
    return db.select(model).where(model.id.not_in(linked)).order_by(model.id)


def sync_customers() -> int:
    """Turn new leads, enquiries and website accounts into customers. Cheap when nothing is new."""
    added = 0
    for q in db.session.scalars(_unlinked(QuoteRequest, "lead")):
        _upsert("lead", q.id, name=q.name, phone=q.phone, email=q.email, company=q.company,
                city=q.city, state=q.state, language=q.language, seen_at=q.created_at)
        added += 1
    for e in db.session.scalars(_unlinked(ContactRequest, "enquiry")):
        _upsert("enquiry", e.id, name=e.name, phone=e.phone, email=e.email, company=e.company, seen_at=e.created_at)
        added += 1
    for u in db.session.scalars(_unlinked(User, "account").where(User.role == "customer")):
        _upsert("account", u.id, name=u.name, phone=u.phone, email=None if u.email.endswith(".invalid") else u.email,
                company=getattr(u, "company", None), seen_at=u.created_at)
        added += 1
    if added:
        db.session.commit()
    return added


def customer_records(customer):
    """Leads (quotes/orders), enquiries and website accounts behind one customer."""
    ids = {"lead": [], "enquiry": [], "account": []}
    for s in customer.sources:
        ids.setdefault(s.kind, []).append(s.source_id)
    quotes = db.session.scalars(
        db.select(QuoteRequest).where(QuoteRequest.id.in_(ids["lead"])).order_by(QuoteRequest.created_at.desc())
    ).all() if ids["lead"] else []
    enquiries = db.session.scalars(
        db.select(ContactRequest).where(ContactRequest.id.in_(ids["enquiry"])).order_by(ContactRequest.created_at.desc())
    ).all() if ids["enquiry"] else []
    accounts = db.session.scalars(db.select(User).where(User.id.in_(ids["account"]))).all() if ids["account"] else []
    return quotes, enquiries, accounts


def claim(customer, user) -> bool:
    """Atomic: only succeeds if nobody claimed the customer in the meantime."""
    result = db.session.execute(
        db.update(Customer).where(Customer.id == customer.id, Customer.owner_id.is_(None))
        .values(owner_id=user.id, claimed_at=now(), has_new_enquiry=False)
    )
    db.session.commit()
    db.session.refresh(customer)
    return result.rowcount == 1


def assign(customer, user_id):
    customer.owner_id = user_id
    customer.claimed_at = now() if user_id else None
    for f in customer.open_followups:
        f.user_id = user_id
    db.session.commit()


# --------------------------------------------------------------------------- calling

def agent_for(user):
    return db.session.scalar(db.select(CallAgent).filter_by(user_id=user.id))


def default_cli():
    return db.session.scalar(
        db.select(CliNumber).filter_by(is_active=True).order_by(CliNumber.is_default.desc(), CliNumber.id)
    )


def active_call(user):
    """A call the RM started in the last 15 minutes that hasn't finished."""
    return db.session.scalar(
        db.select(CallLog).where(
            CallLog.user_id == user.id, CallLog.status.not_in(FINAL_STATUSES),
            CallLog.started_at >= now() - timedelta(minutes=15),
        ).order_by(CallLog.id.desc())
    )


def start_call(customer, user, cli=None):
    """Returns (call, error). The call row exists even when the provider refused it."""
    if not customer.phone:
        return None, "This customer has no phone number."
    if customer.stage == "do-not-call":
        return None, "This customer is marked Do not call."
    agent = agent_for(user)
    if not agent or not agent.is_active:
        return None, "You don't have a calling profile yet — ask an admin to add you under Calling → Settings."
    busy = active_call(user)
    if busy:
        return busy, "You're already on a call. Finish it (or mark it ended) before starting another."
    cli = cli or agent.cli or default_cli()

    call = CallLog(
        ref=new_ref(), customer_id=customer.id, user_id=user.id, direction="outbound",
        cli_number=cli.number if cli else None, agent_number=agent.agent_number,
        customer_number=customer.phone, status="initiated", started_at=now(),
        provider="simulator" if provider.is_simulator() else "doocti",
    )
    db.session.add(call)
    customer.last_call_at = call.started_at
    db.session.commit()

    result = provider.click_to_call(
        ref=call.ref, agent_number=agent.agent_number, customer_number=customer.phone,
        cli_number=cli.number if cli else "", agent_id=agent.provider_agent_id or "",
        campaign=(cli.provider_ref if cli else "") or "",
    )
    if result.ok:
        call.status = "ringing"
        call.provider_call_id = result.provider_call_id or None
    else:
        call.status, call.error, call.ended_at = "failed", (result.error or "")[:255], now()
        _after_final(call)
    db.session.commit()
    return call, (None if result.ok else result.error)


_RANK = {"initiated": 0, "ringing": 1, "in-progress": 2}


def apply_update(call, upd) -> str:
    """Merge one webhook update into a call. Late or repeated events never move it backwards."""
    was_final = call.is_final
    new = upd.status
    if new:
        if new in FINAL_STATUSES:
            call.status = new  # the final CDR is authoritative, even over an earlier final event
        elif not was_final and _RANK.get(new, 0) >= _RANK.get(call.status, 0):
            call.status = new
    if upd.raw_status:
        call.provider_status = upd.raw_status
    if upd.call_id and not call.provider_call_id:
        call.provider_call_id = upd.call_id[:120]
    for attr, value in (("answered_at", upd.answered_at), ("ended_at", upd.ended_at),
                        ("recording_url", upd.recording_url), ("hangup_cause", upd.hangup_cause)):
        if value:
            setattr(call, attr, value)
    if upd.started_at and call.direction == "inbound":
        call.started_at = upd.started_at
    if call.status == "in-progress" and not call.answered_at:
        call.answered_at = now()
    if upd.duration is not None:
        call.duration_sec = upd.duration
    if upd.talk is not None:
        call.talk_sec = upd.talk
    if call.is_final:
        call.ended_at = call.ended_at or now()
        if not call.duration_sec:
            call.duration_sec = max(0, int((call.ended_at - call.started_at).total_seconds()))
        if call.status == "completed" and not call.talk_sec and call.answered_at:
            call.talk_sec = max(0, int((call.ended_at - call.answered_at).total_seconds()))
        if not was_final:
            _after_final(call)
    return call.status


def _after_final(call):
    """Bookkeeping when a call ends: customer counters, missed-call callbacks."""
    c = call.customer
    if not c:
        return
    c.last_call_at = call.started_at
    c.last_call_status = call.status
    if call.status == "completed":
        c.failed_attempts = 0
        c.has_new_enquiry = False
        if c.stage == "new":
            c.stage = "contacted"
    elif call.direction == "outbound" and call.status != "agent-missed":
        c.failed_attempts = (c.failed_attempts or 0) + 1
    if call.direction == "inbound" and call.status != "completed" and c.owner_id:
        db.session.add(FollowUp(
            customer_id=c.id, user_id=c.owner_id, kind="missed-call", due_at=now(),
            note="Missed incoming call — call back", call_id=call.id,
        ))


def handle_webhook(payload: dict):
    """Store the raw event, find (or create, for inbound) the call, apply the update."""
    upd = provider.parse_webhook(payload)
    event = CallEvent(status=upd.status, raw_status=upd.raw_status, payload=json.dumps(payload, default=str)[:20000])
    db.session.add(event)

    call = None
    if upd.ref:
        call = db.session.scalar(db.select(CallLog).filter_by(ref=upd.ref))
    if call is None and upd.call_id:
        call = db.session.scalar(db.select(CallLog).filter_by(provider_call_id=upd.call_id))
    if call is None and upd.direction == "inbound" and upd.customer_number:
        call = _inbound_call(upd)
    if call is None:
        event.result = "No matching call (unknown reference / call id)."
        db.session.commit()
        return None, event

    event.call_id = call.id
    status = apply_update(call, upd)
    event.result = f"Call #{call.id} → {status}"
    db.session.commit()
    return call, event


def _inbound_call(upd):
    customer = _find_customer(upd.customer_number, None)
    if customer is None:
        customer = Customer(name=normalize(upd.customer_number) or upd.customer_number, source="inbound",
                            phone=normalize(upd.customer_number), phone_key=phone_key(upd.customer_number),
                            first_seen_at=now())
        db.session.add(customer)
        db.session.flush()
    agent = None
    if upd.agent_number:
        key = phone_key(upd.agent_number)
        agent = next((a for a in db.session.scalars(db.select(CallAgent)) if phone_key(a.agent_number) == key), None)
    call = CallLog(
        ref=new_ref(), customer_id=customer.id, direction="inbound", provider="doocti",
        user_id=agent.user_id if agent else customer.owner_id,
        customer_number=normalize(upd.customer_number), agent_number=upd.agent_number, cli_number=upd.cli,
        provider_call_id=(upd.call_id or "")[:120] or None, status="ringing", started_at=upd.started_at or now(),
    )
    db.session.add(call)
    db.session.flush()
    return call


def simulate(call, result):
    """Simulator: build the same kind of payload Doocti would post and run it through the webhook path."""
    talk = {"completed": secrets.choice([42, 75, 128, 196, 263, 340])}.get(result, 0)
    ring = secrets.choice([8, 12, 17, 23])
    start = call.started_at
    payload = {
        "reference": call.ref, "call_id": call.provider_call_id or "sim-" + call.ref,
        "status": {"completed": "ANSWERED", "no-answer": "NO ANSWER", "busy": "BUSY",
                   "agent-missed": "AGENT NO ANSWER", "failed": "FAILED", "in-progress": "in progress"}[result],
        "agent_number": call.agent_number, "customer_number": call.customer_number,
        "start_time": start.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if result != "in-progress":
        payload.update(end_time=now().strftime("%Y-%m-%d %H:%M:%S"), duration=ring + talk, talk_time=talk)
        if talk:
            payload["recording_url"] = f"sim:{call.ref}"
    return handle_webhook(payload)


def end_stale(call):
    """Manual 'mark as ended' for a call whose webhook never arrived."""
    call.status = "failed" if not call.answered_at else "completed"
    call.error = (call.error or "Ended manually — no final status from the provider.")[:255]
    call.ended_at = now()
    _after_final(call)
    db.session.commit()


# --------------------------------------------------------------------------- queue

def queue_for(user_id, limit=100):
    """The RM's work list, most urgent first. One row per customer."""
    t = now()
    end_today = datetime.combine(t.date(), time.max)
    s = provider.settings()
    items = {}

    def add(customer, priority, reason, tone, due=None, followup=None):
        current = items.get(customer.id)
        if current is None or priority < current["priority"]:
            items[customer.id] = {"customer": customer, "priority": priority, "reason": reason, "tone": tone,
                                  "due": due, "followup": followup}

    for f in db.session.scalars(
        db.select(FollowUp).join(Customer).where(
            FollowUp.user_id == user_id, FollowUp.status == "open", FollowUp.due_at <= end_today,
            Customer.stage != "do-not-call",
        ).order_by(FollowUp.due_at)
    ):
        if f.due_at <= t:
            late = t - f.due_at
            add(f.customer, 1, ("Missed call — call back" if f.kind == "missed-call" else "Callback due")
                + (f" · {late.days}d overdue" if late.days else ""), "danger", f.due_at, f)
        else:
            add(f.customer, 3, f"Callback at {f.due_at:%I:%M %p}", "info", f.due_at, f)

    owned = db.session.scalars(
        db.select(Customer).where(Customer.owner_id == user_id, Customer.stage.in_(OPEN_STAGES),
                                  Customer.phone.isnot(None))
    ).all()
    retry_before = t - timedelta(minutes=s["retry_gap_minutes"])
    for c in owned:
        has_open = any(f.status == "open" for f in c.followups)
        if c.has_new_enquiry:
            add(c, 2, "New enquiry from this customer", "warning", c.last_enquiry_at)
        elif c.last_call_at is None:
            add(c, 2, "Claimed — not called yet", "warning", c.claimed_at)
        elif (not has_open and c.last_call_status not in (None, "completed")
              and 0 < c.failed_attempts < s["max_attempts"] and c.last_call_at <= retry_before):
            add(c, 4, f"Retry — attempt {c.failed_attempts + 1} of {s['max_attempts']}", "neutral", c.last_call_at)

    return sorted(items.values(), key=lambda i: (i["priority"], i["due"] or datetime.min))[:limit]


def due_count(user_id) -> int:
    return db.session.scalar(
        db.select(db.func.count(FollowUp.id)).where(
            FollowUp.user_id == user_id, FollowUp.status == "open", FollowUp.due_at <= now()
        )
    ) or 0


# --------------------------------------------------------------------------- dashboard

def period(name, start=None, end=None):
    today = now().date()
    if name == "custom" and start and end:
        return min(start, end), max(start, end)
    days = {"today": 0, "7d": 6, "30d": 29, "90d": 89}.get(name)
    if name == "month":
        return today.replace(day=1), today
    return today - timedelta(days=days if days is not None else 6), today


def dashboard_stats(start: date, end: date, user_ids=None):
    lo, hi = datetime.combine(start, time.min), datetime.combine(end, time.max)
    t = now()

    def scoped(stmt, col):
        return stmt.where(col.in_(user_ids)) if user_ids is not None else stmt

    calls = db.session.scalars(scoped(
        db.select(CallLog).where(CallLog.started_at.between(lo, hi)), CallLog.user_id)).all()
    out = [c for c in calls if c.direction == "outbound"]
    inbound = [c for c in calls if c.direction == "inbound"]
    connected = [c for c in calls if c.is_connected]
    talk = sum(c.talk_sec or 0 for c in connected)

    claimed = db.session.scalar(scoped(db.select(db.func.count(Customer.id)).where(
        Customer.claimed_at.between(lo, hi)), Customer.owner_id)) or 0
    unclaimed = db.session.scalar(db.select(db.func.count(Customer.id)).where(
        Customer.owner_id.is_(None), Customer.stage != "do-not-call")) or 0
    fu = lambda *conds: db.session.scalar(scoped(  # noqa: E731
        db.select(db.func.count(FollowUp.id)).where(*conds), FollowUp.user_id)) or 0
    followups = {
        "overdue": fu(FollowUp.status == "open", FollowUp.due_at < t),
        "due": fu(FollowUp.status == "open", FollowUp.due_at.between(lo, hi)),
        "done": fu(FollowUp.status == "done", FollowUp.done_at.between(lo, hi)),
        "upcoming": fu(FollowUp.status == "open", FollowUp.due_at >= t),
    }

    # Per RM
    rm_ids = set(c.user_id for c in calls if c.user_id)
    rm_ids |= set(db.session.scalars(db.select(CallAgent.user_id)))
    if user_ids is not None:
        rm_ids &= set(user_ids)
    users = {u.id: u for u in db.session.scalars(db.select(User).where(User.id.in_(rm_ids)))} if rm_ids else {}
    owned = dict(db.session.execute(db.select(Customer.owner_id, db.func.count(Customer.id))
                                    .where(Customer.owner_id.in_(rm_ids)).group_by(Customer.owner_id)).all()) if rm_ids else {}
    claimed_by = dict(db.session.execute(db.select(Customer.owner_id, db.func.count(Customer.id))
                                         .where(Customer.owner_id.in_(rm_ids), Customer.claimed_at.between(lo, hi))
                                         .group_by(Customer.owner_id)).all()) if rm_ids else {}
    overdue_by = dict(db.session.execute(db.select(FollowUp.user_id, db.func.count(FollowUp.id))
                                         .where(FollowUp.user_id.in_(rm_ids), FollowUp.status == "open", FollowUp.due_at < t)
                                         .group_by(FollowUp.user_id)).all()) if rm_ids else {}
    done_by = dict(db.session.execute(db.select(FollowUp.user_id, db.func.count(FollowUp.id))
                                      .where(FollowUp.user_id.in_(rm_ids), FollowUp.status == "done", FollowUp.done_at.between(lo, hi))
                                      .group_by(FollowUp.user_id)).all()) if rm_ids else {}
    rows = []
    for uid, u in users.items():
        mine = [c for c in calls if c.user_id == uid]
        mine_out = [c for c in mine if c.direction == "outbound"]
        mine_conn = [c for c in mine if c.is_connected]
        mine_talk = sum(c.talk_sec or 0 for c in mine_conn)
        rows.append({
            "user": u, "owned": owned.get(uid, 0), "claimed": claimed_by.get(uid, 0),
            "attempts": len(mine_out), "inbound": len(mine) - len(mine_out), "connected": len(mine_conn),
            "rate": round(len(mine_conn) / len(mine) * 100) if mine else 0,
            "talk": mine_talk, "avg": round(mine_talk / len(mine_conn)) if mine_conn else 0,
            "converted": sum(1 for c in mine if c.outcome == "converted"),
            "overdue": overdue_by.get(uid, 0), "done": done_by.get(uid, 0),
            "last": max((c.started_at for c in mine), default=None),
        })
    rows.sort(key=lambda r: (-r["attempts"], r["user"].name))

    # Daily attempts vs connected
    span = (end - start).days + 1
    daily = []
    if span <= 92:
        for i in range(span):
            d = start + timedelta(days=i)
            day_calls = [c for c in calls if c.started_at.date() == d]
            daily.append({"day": d, "total": len(day_calls), "connected": sum(1 for c in day_calls if c.is_connected)})
    peak = max((d["total"] for d in daily), default=0) or 1
    for d in daily:
        d["pct"], d["cpct"] = round(d["total"] / peak * 100, 1), round(d["connected"] / peak * 100, 1)

    def counts(attr, values):
        tally = {}
        for c in calls:
            v = getattr(c, attr)
            if v:
                tally[v] = tally.get(v, 0) + 1
        top = max(tally.values(), default=0) or 1
        return [{"key": k, "count": tally[k], "pct": round(tally[k] / top * 100, 1)} for k in values if tally.get(k)]

    from .models import CALL_OUTCOMES, FINAL_STATUSES as FS
    return {
        "attempts": len(out), "inbound": len(inbound),
        "missed_inbound": sum(1 for c in inbound if c.is_final and not c.is_connected),
        "connected": len(connected), "rate": round(len(connected) / len(calls) * 100) if calls else 0,
        "talk": talk, "avg": round(talk / len(connected)) if connected else 0,
        "claimed": claimed, "unclaimed": unclaimed, "followups": followups,
        "converted": sum(1 for c in calls if c.outcome == "converted"),
        "undisposed": sum(1 for c in calls if c.is_final and not c.outcome and c.direction == "outbound"),
        "rows": rows, "daily": daily, "outcomes": counts("outcome", CALL_OUTCOMES), "statuses": counts("status", FS),
    }
