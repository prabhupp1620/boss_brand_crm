"""`flask calls-demo` — a month of sample calling activity. `--remove` deletes only what it added.

Tags: users and customers use @bossbrand.demo emails / source "demo", call refs
start with "demo", caller IDs are labelled "[demo] …", and the admin's agent
profile (only if it didn't have one) has provider_agent_id "demo".
"""
import random
import secrets
from datetime import datetime, time, timedelta

from ..extensions import db
from ..models import User
from .models import CallAgent, CallEvent, CallLog, CliNumber, Customer, FollowUp
from .phone import normalize, phone_key
from .services import now

DOMAIN = "@bossbrand.demo"
RMS = (("Neha Kapoor", "7000010001"), ("Rahul Verma", "7000010002"), ("Aisha Siddiqui", "7000010003"))
CUSTOMERS = (
    ("Karthik Raman", "Zenith Software", "Bengaluru", "Karnataka", "Tamil"),
    ("Pooja Shah", "Shah Pharma", "Ahmedabad", "Gujarat", "Gujarati"),
    ("Amit Joshi", "Joshi Events", "Pune", "Maharashtra", "Marathi"),
    ("Sana Mirza", "Mirza Hospitality", "Hyderabad", "Telangana", "Hindi"),
    ("Rajesh Kumar", "RK Logistics", "Chennai", "Tamil Nadu", "Tamil"),
    ("Meera Pillai", "Coastal Schools Trust", "Kochi", "Kerala", "Malayalam"),
    ("Vivek Agarwal", "Agarwal Steels", "Kolkata", "West Bengal", "Hindi"),
    ("Divya Menon", "Bloom Interiors", "Bengaluru", "Karnataka", "English"),
    ("Harpreet Singh", "Punjab Motors", "Ludhiana", "Punjab", "Punjabi"),
    ("Nikhil Rao", "CloudNine Startups", "Bengaluru", "Karnataka", "English"),
    ("Anjali Desai", "Desai & Co CA", "Mumbai", "Maharashtra", "Marathi"),
    ("Farhan Ali", "Ali Sports Club", "Lucknow", "Uttar Pradesh", "Urdu"),
    ("Swati Kulkarni", "Kulkarni Dental", "Nagpur", "Maharashtra", "Marathi"),
    ("Arvind Nair", "Nair Builders", "Thrissur", "Kerala", "Malayalam"),
    ("Gaurav Mehta", "FitFirst Gyms", "Delhi", "Delhi", "Hindi"),
    ("Lavanya Reddy", "Reddy Textiles", "Vijayawada", "Andhra Pradesh", "Telugu"),
    ("Siddharth Jain", "Jain Jewellers", "Jaipur", "Rajasthan", "Hindi"),
    ("Priyanka Bose", "Bose Media", "Kolkata", "West Bengal", "Bengali"),
    ("Tarun Malhotra", "Malhotra Foods", "Chandigarh", "Punjab", "Hindi"),
    ("Neelam Gupta", "Little Stars Preschool", "Indore", "Madhya Pradesh", "Hindi"),
    ("Kiran Shetty", "Shetty Cafe Chain", "Mangaluru", "Karnataka", "Kannada"),
    ("Rohit Bansal", "Bansal Hardware", "Gurugram", "Haryana", "Hindi"),
    ("Isha Kapoor", "Startup Grind Delhi", "Delhi", "Delhi", "English"),
    ("Manish Tiwari", "Tiwari Coaching", "Patna", "Bihar", "Hindi"),
)
NOTES = {
    "interested": ["Wants 200 polos with embroidered logo, asked for samples.", "Interested in hoodies for the annual offsite.",
                   "Needs a quote for 150 round-necks, two colours."],
    "callback": ["Asked to call back after their purchase meeting.", "Busy in a meeting, call tomorrow morning.",
                 "Will confirm quantity with HR and call back."],
    "quote-requested": ["Sent quote request for 300 caps + totes.", "Wants pricing for 3 size runs, emailed catalogue."],
    "converted": ["Confirmed the order — PO coming by email.", "Approved samples, order placed for 250 units."],
    "not-interested": ["Already have a vendor this year.", "Budget cut, not ordering now."],
    "wrong-number": ["Number belongs to someone else."],
}


def _at(day, rng):
    return datetime.combine(day, time(rng.randint(10, 18), rng.randint(0, 59), rng.randint(0, 59)))


def seed_demo(echo=print):
    if db.session.scalar(db.select(Customer.id).filter_by(source="demo").limit(1)):
        echo("Calling demo data is already loaded. Run `flask calls-demo --remove` first to reload it.")
        return
    rng = random.Random(20261124)
    t = now()
    today = t.date()

    # Caller IDs
    # 0800000xxxx is not a real allocation, so these never collide with your Doocti numbers.
    sales = CliNumber(number=normalize("08000000101"), label="[demo] Sales line", is_default=not db.session.scalar(
        db.select(CliNumber.id).filter_by(is_default=True).limit(1)), is_active=True)
    support = CliNumber(number=normalize("08000000102"), label="[demo] Support line", is_active=True)
    db.session.add_all([sales, support])
    db.session.flush()

    # RMs (cannot sign in: random password) + the first admin so they can try calling
    rms = []
    for name, mobile in RMS:
        u = User(name=name, email=name.lower().replace(" ", ".") + DOMAIN, role="staff", is_active=True)
        u.set_password(secrets.token_urlsafe(24))
        db.session.add(u)
        db.session.flush()
        db.session.add(CallAgent(user_id=u.id, agent_number=normalize(mobile), cli_id=sales.id))
        rms.append(u)
    admin = db.session.scalar(db.select(User).filter_by(role="admin", is_active=True).order_by(User.id))
    if admin:
        if not db.session.scalar(db.select(CallAgent).filter_by(user_id=admin.id)):
            db.session.add(CallAgent(user_id=admin.id, agent_number=normalize("7000010009"), provider_agent_id="demo",
                                     cli_id=sales.id))
        rms.append(admin)
    db.session.flush()

    customers, calls, followups = [], 0, 0
    for i, (name, company, city, state, lang) in enumerate(CUSTOMERS):
        phone = f"70000{20001 + i}"
        first_seen = datetime.combine(today - timedelta(days=rng.randint(1, 34)), time(rng.randint(9, 20), rng.randint(0, 59)))
        c = Customer(name=name, company=company, city=city, state=state, language=lang, source="demo",
                     phone=normalize(phone), phone_key=phone_key(phone), email=name.lower().replace(" ", ".") + DOMAIN,
                     first_seen_at=first_seen, last_enquiry_at=first_seen, stage="new")
        db.session.add(c)
        customers.append(c)
    db.session.flush()

    # Last 5 stay unclaimed (claim board); the admin gets 4 so their queue isn't empty.
    claimed = customers[:-5]
    for idx, c in enumerate(claimed):
        owner = admin if admin and idx in (0, 5, 10, 15) else rms[idx % len(RMS)]
        c.owner_id = owner.id
        c.claimed_at = min(c.first_seen_at + timedelta(hours=rng.randint(1, 30)), t - timedelta(hours=2))
        agent_number = normalize(dict(RMS).get(owner.name, "7000010009"))

        if admin and owner.id == admin.id and idx == 0:
            continue  # claimed, never called -> "not called yet" in the queue

        n_calls = rng.randint(1, 6)
        day = c.claimed_at.date()
        connected_once = False
        failed_streak = 0
        last_call = None
        for k in range(n_calls):
            if day > today:
                break
            started = _at(day, rng)
            if started > t - timedelta(minutes=30):
                break
            roll = rng.random()
            if roll < 0.52:
                status = "completed"
            elif roll < 0.74:
                status = "no-answer"
            elif roll < 0.86:
                status = "busy"
            elif roll < 0.94:
                status = "agent-missed"
            else:
                status = "failed"
            inbound = connected_once and rng.random() < 0.12
            talk = rng.choice([35, 62, 94, 133, 187, 245, 320, 410]) if status == "completed" else 0
            ring = rng.randint(6, 28)
            if status == "completed":
                outcome = rng.choice(["interested", "interested", "callback", "quote-requested", "converted", "not-interested"])
                connected_once = True
                failed_streak = 0
            else:
                outcome = {"no-answer": "no-answer", "busy": "busy"}.get(status, None if status == "agent-missed" else "other")
                if not inbound and status != "agent-missed":
                    failed_streak += 1
            call = CallLog(
                ref="demo" + secrets.token_hex(6), customer_id=c.id, user_id=owner.id,
                direction="inbound" if inbound else "outbound", provider="simulator",
                cli_number=sales.number, agent_number=agent_number, customer_number=c.phone, status=status,
                started_at=started, answered_at=started + timedelta(seconds=ring) if talk else None,
                ended_at=started + timedelta(seconds=ring + talk), duration_sec=ring + talk, talk_sec=talk,
                recording_url=("sim:demo" if talk else None), outcome=outcome,
                notes=rng.choice(NOTES.get(outcome, [""])) or None, disposed_at=started + timedelta(seconds=ring + talk + 60),
                provider_call_id="sim-demo-" + secrets.token_hex(5),
            )
            db.session.add(call)
            calls += 1
            last_call = call
            if outcome == "converted":
                c.stage = "won"
            elif outcome == "not-interested":
                c.stage = "lost"
            elif outcome in ("interested", "quote-requested") and c.stage not in ("won", "lost"):
                c.stage = "quoted" if outcome == "quote-requested" else "interested"
            elif status == "completed" and c.stage == "new":
                c.stage = "contacted"
            day = day + timedelta(days=rng.randint(1, 4))

        if last_call:
            c.last_call_at, c.last_call_status = last_call.started_at, last_call.status
            c.failed_attempts = min(failed_streak, 2)
        db.session.flush()

        # Follow-ups: a done one in the past, and an open one for live customers
        if last_call and rng.random() < 0.5:
            db.session.add(FollowUp(customer_id=c.id, user_id=owner.id, kind="callback", status="done",
                                    due_at=last_call.started_at - timedelta(days=1), done_at=last_call.started_at,
                                    note="Follow up on samples", created_by_id=owner.id))
            followups += 1
        if c.stage in ("contacted", "interested", "quoted") and last_call:
            choice = rng.random()
            if admin and owner.id == admin.id or choice < 0.3:
                due = t - timedelta(hours=rng.randint(2, 40))      # overdue
            elif choice < 0.55:
                due = t.replace(minute=0, second=0) + timedelta(hours=rng.randint(1, 4))  # later today
            else:
                due = datetime.combine(today + timedelta(days=rng.randint(1, 6)), time(rng.choice([10, 11, 15, 16]), 0))
            db.session.add(FollowUp(customer_id=c.id, user_id=owner.id, kind="callback", due_at=due,
                                    note=rng.choice(["Confirm quantity and sizes", "Share revised quote",
                                                     "Check if samples arrived", "Discuss delivery date"]),
                                    created_by_id=owner.id, call_id=last_call.id))
            followups += 1

    # One missed incoming call with an auto callback, for the first RM
    c = claimed[1]
    started = t - timedelta(hours=1, minutes=12)
    missed = CallLog(ref="demo" + secrets.token_hex(6), customer_id=c.id, user_id=c.owner_id, direction="inbound",
                     provider="simulator", cli_number=sales.number, customer_number=c.phone, status="no-answer",
                     started_at=started, ended_at=started + timedelta(seconds=25), duration_sec=25)
    db.session.add(missed)
    db.session.flush()
    db.session.add(FollowUp(customer_id=c.id, user_id=c.owner_id, kind="missed-call", due_at=started,
                            note="Missed incoming call — call back", call_id=missed.id))
    calls += 1
    followups += 1
    db.session.commit()

    echo(f"✓ Calling demo: {len(RMS)} RMs{' + agent profile for ' + admin.name if admin else ''}, 2 caller IDs, "
         f"{len(customers)} customers ({len(claimed)} claimed, {len(customers) - len(claimed)} on the claim board), "
         f"{calls} calls, {followups} follow-ups.")
    echo("  Remove it later with: flask --app run.py calls-demo --remove")


def remove_demo(echo=print):
    demo_customers = db.select(Customer.id).filter_by(source="demo")
    demo_users = db.select(User.id).where(User.email.like("%" + DOMAIN))
    n_calls = db.session.execute(db.delete(CallLog).where(db.or_(
        CallLog.ref.like("demo%"), CallLog.customer_id.in_(demo_customers)))).rowcount
    db.session.execute(db.delete(CallEvent).where(CallEvent.call_id.is_(None), CallEvent.payload.like('%"reference": "demo%')))
    n_fu = db.session.execute(db.delete(FollowUp).where(FollowUp.customer_id.in_(demo_customers))).rowcount
    n_cust = db.session.execute(db.delete(Customer).where(Customer.source == "demo")).rowcount
    n_agents = db.session.execute(db.delete(CallAgent).where(db.or_(
        CallAgent.user_id.in_(demo_users), CallAgent.provider_agent_id == "demo"))).rowcount
    n_users = db.session.execute(db.delete(User).where(User.email.like("%" + DOMAIN))).rowcount
    n_nums = db.session.execute(db.delete(CliNumber).where(CliNumber.label.like("[demo]%"))).rowcount
    db.session.commit()
    echo(f"✓ Removed {n_users} demo RMs, {n_agents} agent profiles, {n_nums} caller IDs, {n_cust} customers, "
         f"{n_calls} calls, {n_fu} follow-ups.")
