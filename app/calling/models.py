"""Calling module tables. Everything is prefixed `call_`.

A *customer* is one person we can phone, de-duplicated by phone number (or
email when no phone was given). Customers are built from the website's quote
requests (leads), contact-form enquiries and customer accounts; the link rows
in `call_customer_sources` record which of those each customer came from, so
the website's own tables are never modified.
"""
from datetime import datetime

from ..extensions import db
from .phone import display_number, mask_number

CUSTOMER_STAGES = ("new", "contacted", "interested", "quoted", "won", "lost", "do-not-call")
OPEN_STAGES = ("new", "contacted", "interested", "quoted")
SOURCE_KINDS = ("lead", "enquiry", "account", "inbound", "manual", "demo")

CALL_STATUSES = (
    "initiated", "ringing", "in-progress",
    "completed", "no-answer", "busy", "agent-missed", "failed", "cancelled",
)
FINAL_STATUSES = ("completed", "no-answer", "busy", "agent-missed", "failed", "cancelled")
CALL_OUTCOMES = (
    "interested", "callback", "quote-requested", "converted", "not-interested",
    "wrong-number", "no-answer", "busy", "switched-off", "other",
)
FOLLOWUP_KINDS = ("callback", "missed-call", "follow-up")
FOLLOWUP_STATUSES = ("open", "done", "cancelled")


def label(value) -> str:
    return (value or "").replace("-", " ").capitalize()


def fmt_duration(seconds) -> str:
    """95 -> '1m 35s', 3700 -> '1h 1m'."""
    if not seconds:
        return "0s"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {s:02d}s" if s else f"{m}m"
    return f"{s}s"


class CliNumber(db.Model):
    """A caller ID (CLI / DID) rented from Doocti. Shown on the customer's phone."""

    __tablename__ = "call_cli_numbers"

    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(20), unique=True, nullable=False)
    label = db.Column(db.String(80), nullable=False)
    provider_ref = db.Column(db.String(80))  # Doocti campaign / DID id, if their API wants one
    is_default = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    notes = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    @property
    def display(self) -> str:
        return display_number(self.number)


class CallAgent(db.Model):
    """Links a CRM user (an RM) to the phone Doocti rings first (leg A)."""

    __tablename__ = "call_agents"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    agent_number = db.Column(db.String(20), nullable=False)
    provider_agent_id = db.Column(db.String(80))  # Doocti user / extension id, if needed
    cli_id = db.Column(db.Integer, db.ForeignKey("call_cli_numbers.id", ondelete="SET NULL"))
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    user = db.relationship("User")
    cli = db.relationship("CliNumber")


class Customer(db.Model):
    __tablename__ = "call_customers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False)
    company = db.Column(db.String(200))  # name as typed; the linked record is `organisation`
    company_id = db.Column(db.Integer, db.ForeignKey("crm_companies.id", ondelete="SET NULL"), index=True)
    phone = db.Column(db.String(20))
    phone_key = db.Column(db.String(15), unique=True)  # last 10 digits, used for matching
    email = db.Column(db.String(254), index=True)
    city = db.Column(db.String(120))
    state = db.Column(db.String(80))
    language = db.Column(db.String(40))

    stage = db.Column(db.String(20), nullable=False, default="new")
    source = db.Column(db.String(20), nullable=False, default="manual")
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), index=True)
    claimed_at = db.Column(db.DateTime)

    first_seen_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    last_enquiry_at = db.Column(db.DateTime)
    has_new_enquiry = db.Column(db.Boolean, nullable=False, default=False)

    # Kept up to date by every finished call so the queue needs no aggregates.
    last_call_at = db.Column(db.DateTime)
    last_call_status = db.Column(db.String(20))
    failed_attempts = db.Column(db.Integer, nullable=False, default=0)  # since the last connected call

    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    owner = db.relationship("User", foreign_keys=[owner_id])
    sources = db.relationship("CustomerSource", backref="customer", cascade="all, delete-orphan")
    followups = db.relationship(
        "FollowUp", backref="customer", cascade="all, delete-orphan", order_by="FollowUp.due_at"
    )

    __table_args__ = (db.Index("ix_call_customers_owner_stage", "owner_id", "stage"),)

    @property
    def initials(self) -> str:
        parts = [p for p in (self.name or "").replace("+", "").split() if p and p[0].isalpha()]
        if not parts:
            return "#"
        return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()

    @property
    def phone_display(self) -> str:
        return display_number(self.phone) if self.phone else ""

    @property
    def phone_masked(self) -> str:
        return mask_number(self.phone) if self.phone else ""

    @property
    def stage_label(self) -> str:
        return label(self.stage)

    @property
    def is_callable(self) -> bool:
        return bool(self.phone) and self.stage != "do-not-call"

    @property
    def open_followups(self):
        return [f for f in self.followups if f.status == "open"]

    @property
    def next_followup(self):
        items = self.open_followups
        return items[0] if items else None


class CustomerSource(db.Model):
    """Which website record (lead, enquiry, account) a customer came from."""

    __tablename__ = "call_customer_sources"

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("call_customers.id", ondelete="CASCADE"), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    source_id = db.Column(db.Integer, nullable=False)
    seen_at = db.Column(db.DateTime)

    __table_args__ = (db.UniqueConstraint("kind", "source_id", name="uq_call_source"),)


class CallLog(db.Model):
    __tablename__ = "call_logs"

    id = db.Column(db.Integer, primary_key=True)
    ref = db.Column(db.String(32), unique=True, nullable=False)  # sent to Doocti, echoed back in webhooks
    customer_id = db.Column(db.Integer, db.ForeignKey("call_customers.id", ondelete="SET NULL"), index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), index=True)
    direction = db.Column(db.String(10), nullable=False, default="outbound")

    cli_number = db.Column(db.String(20))
    agent_number = db.Column(db.String(20))
    customer_number = db.Column(db.String(20))

    status = db.Column(db.String(20), nullable=False, default="initiated")
    provider = db.Column(db.String(20), nullable=False, default="simulator")
    provider_call_id = db.Column(db.String(120), unique=True)
    provider_status = db.Column(db.String(60))
    hangup_cause = db.Column(db.String(120))
    error = db.Column(db.String(255))

    started_at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    answered_at = db.Column(db.DateTime)
    ended_at = db.Column(db.DateTime)
    duration_sec = db.Column(db.Integer, nullable=False, default=0)  # whole call, ring time included
    talk_sec = db.Column(db.Integer, nullable=False, default=0)      # customer connected

    recording_url = db.Column(db.String(1024))

    outcome = db.Column(db.String(30))
    notes = db.Column(db.Text)
    disposed_at = db.Column(db.DateTime)

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    customer = db.relationship("Customer")
    user = db.relationship("User")
    events = db.relationship("CallEvent", backref="call", order_by="CallEvent.id", cascade="all, delete-orphan")

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATUSES

    @property
    def is_connected(self) -> bool:
        return self.status == "completed"

    @property
    def status_label(self) -> str:
        return {"agent-missed": "RM didn't answer", "no-answer": "Customer didn't answer",
                "in-progress": "On call", "completed": "Connected"}.get(self.status, label(self.status))


class CallEvent(db.Model):
    """Every webhook Doocti sends, kept verbatim for debugging the integration."""

    __tablename__ = "call_events"

    id = db.Column(db.Integer, primary_key=True)
    call_id = db.Column(db.Integer, db.ForeignKey("call_logs.id", ondelete="CASCADE"), index=True)
    received_at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    status = db.Column(db.String(20))
    raw_status = db.Column(db.String(60))
    payload = db.Column(db.Text)
    result = db.Column(db.String(255))


class FollowUp(db.Model):
    __tablename__ = "call_followups"

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("call_customers.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), index=True)
    kind = db.Column(db.String(20), nullable=False, default="callback")
    due_at = db.Column(db.DateTime, nullable=False, index=True)
    note = db.Column(db.String(255))
    status = db.Column(db.String(12), nullable=False, default="open")
    call_id = db.Column(db.Integer, db.ForeignKey("call_logs.id", ondelete="SET NULL"))
    done_at = db.Column(db.DateTime)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    user = db.relationship("User", foreign_keys=[user_id])

    @property
    def kind_label(self) -> str:
        return label(self.kind)
