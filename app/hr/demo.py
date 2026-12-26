"""Demo data for trying out the HR module.

    flask --app run.py hr-demo           # add a sample company
    flask --app run.py hr-demo --remove  # take it all out again

Everything created here is tagged with TAG (employee notes, department and
designation descriptions, holiday and payroll notes) so --remove only touches
demo rows. Dates are relative to today, so the data always looks current:
payroll for the month before last is paid, last month is processed and this
month is a draft.
"""
import random
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from ..extensions import db
from ..models import User
from .models import (
    Attendance,
    Department,
    Designation,
    Employee,
    Holiday,
    LeaveAllocation,
    LeaveRequest,
    LeaveType,
    Payslip,
    PayrollRun,
    SalaryStructure,
)
from .services import check_leave, generate_payslips, holiday_map, weekly_off_days

TAG = "[demo]"

DEPARTMENTS = (
    ("Sales", "SAL", "Corporate and B2B accounts"),
    ("Production", "PRD", "Printing, embroidery and finishing"),
    ("Design", "DSN", "Artwork, mock-ups and samples"),
    ("Accounts", "ACC", "Billing, payroll and compliance"),
    ("Operations", "OPS", "Dispatch, inventory and admin"),
)

DESIGNATIONS = (
    ("Sales Manager", "SAL"), ("Sales Executive", "SAL"),
    ("Production Supervisor", "PRD"), ("Machine Operator", "PRD"), ("Quality Checker", "PRD"),
    ("Graphic Designer", "DSN"), ("Design Intern", "DSN"),
    ("Accountant", "ACC"),
    ("Operations Manager", "OPS"), ("Dispatch Executive", "OPS"),
)

HOLIDAYS = (
    (date(2026, 1, 14), "Makar Sankranti", True),
    (date(2026, 1, 26), "Republic Day", False),
    (date(2026, 3, 4), "Holi", False),
    (date(2026, 4, 3), "Good Friday", False),
    (date(2026, 5, 1), "Maharashtra Day", False),
    (date(2026, 8, 15), "Independence Day", False),
    (date(2026, 9, 14), "Ganesh Chaturthi", False),
    (date(2026, 10, 2), "Gandhi Jayanti", False),
    (date(2026, 10, 20), "Dussehra", False),
    (date(2026, 11, 9), "Diwali", False),
    (date(2026, 11, 10), "Diwali (Padwa)", False),
    (date(2026, 12, 24), "Christmas Eve", True),
    (date(2026, 12, 25), "Christmas", False),
    (date(2027, 1, 1), "New Year's Day", True),
    (date(2027, 1, 26), "Republic Day", False),
)

BANKS = (("HDFC Bank", "HDFC"), ("ICICI Bank", "ICIC"), ("State Bank of India", "SBIN"),
         ("Axis Bank", "UTIB"), ("Kotak Mahindra Bank", "KKBK"))
CITIES = ("Andheri East, Mumbai", "Kothrud, Pune", "Thane West", "Navi Mumbai", "Bhiwandi")


def _month_start(d: date, back: int) -> date:
    """First day of the month `back` months before d (negative = later)."""
    y, m = divmod(d.year * 12 + d.month - 1 - back, 12)
    return date(y, m + 1, 1)


def _employees(today: date):
    """(key, first, last, gender, dept, designation, type, status, joined, exit, dob, manager, basic, salary?)"""
    m1 = _month_start(today, 1)
    soon = lambda n, year: date(year, (today + timedelta(days=n)).month, (today + timedelta(days=n)).day)  # noqa: E731
    return (
        ("rohan", "Rohan", "Mehta", "male", "SAL", "Sales Manager", "full-time", "active",
         date(2021, 6, 1), None, date(1986, 3, 14), None, 60000, True),
        ("priya", "Priya", "Sharma", "female", "SAL", "Sales Executive", "full-time", "active",
         date(2023, 2, 13), None, soon(5, 1994), "rohan", 28000, True),
        ("arjun", "Arjun", "Nair", "male", "SAL", "Sales Executive", "full-time", "probation",
         m1 + timedelta(days=15), None, date(1999, 12, 2), "rohan", 26000, True),
        ("kavya", "Kavya", "Iyer", "female", "SAL", "Sales Executive", "full-time", "notice",
         date(2022, 8, 1), today + timedelta(days=20), date(1995, 6, 9), "rohan", 30000, True),
        ("suresh", "Suresh", "Patil", "male", "PRD", "Production Supervisor", "full-time", "active",
         date(2019, 11, 4), None, date(1981, 7, 22), None, 45000, True),
        ("manoj", "Manoj", "Yadav", "male", "PRD", "Machine Operator", "full-time", "active",
         date(2020, 1, 15), None, date(1990, 1, 30), "suresh", 18000, True),
        ("lakshmi", "Lakshmi", "Devi", "female", "PRD", "Machine Operator", "full-time", "active",
         date(2024, 3, 11), None, soon(18, 1992), "suresh", 17000, True),
        ("imran", "Imran", "Shaikh", "male", "PRD", "Quality Checker", "contract", "active",
         date(2025, 7, 1), None, date(1997, 4, 17), "suresh", 16000, True),
        ("deepak", "Deepak", "Verma", "male", "PRD", "Machine Operator", "full-time", "exited",
         date(2023, 5, 2), m1 + timedelta(days=19), date(1993, 10, 5), "suresh", 17500, True),
        ("ananya", "Ananya", "Ghosh", "female", "DSN", "Graphic Designer", "full-time", "active",
         date(2022, 4, 18), None, date(1991, 8, 27), None, 40000, True),
        ("sneha", "Sneha", "Kulkarni", "female", "DSN", "Design Intern", "intern", "probation",
         today - timedelta(days=12), None, date(2003, 2, 11), "ananya", 0, False),
        ("vikram", "Vikram", "Singh", "male", "ACC", "Accountant", "full-time", "active",
         date(2021, 9, 6), None, date(1988, 11, 19), None, 42000, True),
        ("fatima", "Fatima", "Khan", "female", "OPS", "Operations Manager", "full-time", "active",
         date(2020, 8, 10), None, date(1985, 5, 3), None, 50000, True),
        ("ravi", "Ravi", "Kumar", "male", "OPS", "Dispatch Executive", "part-time", "active",
         date(2024, 10, 1), None, date(1998, 9, 12), "fatima", 12000, True),
    )


def _salary(basic: int) -> dict:
    basic = Decimal(basic)
    hra = (basic * Decimal("0.40")).quantize(Decimal(1))
    special = (basic * Decimal("0.20")).quantize(Decimal(1))
    conveyance = Decimal(1600)
    gross = basic + hra + special + conveyance
    pf = min(basic * Decimal("0.12"), Decimal(1800)).quantize(Decimal(1))
    esi = (gross * Decimal("0.0075")).quantize(Decimal(1)) if gross <= 21000 else Decimal(0)
    pt = Decimal(200) if gross > 10000 else Decimal(0)
    tds = (gross * Decimal("0.05")).quantize(Decimal(1)) if gross * 12 > 700000 else Decimal(0)
    return dict(basic=basic, hra=hra, conveyance=conveyance, special_allowance=special, other_allowance=0,
                pf=pf, esi=esi, professional_tax=pt, tds=tds, other_deduction=0)


def _working(d: date, offs, hols) -> bool:
    return d.weekday() not in offs and d not in hols


def _nth_working(start: date, n: int, offs, hols) -> date:
    """The n-th working day on/after start (n=0 is the first one)."""
    d = start
    while not _working(d, offs, hols):
        d += timedelta(days=1)
    for _ in range(n):
        d += timedelta(days=1)
        while not _working(d, offs, hols):
            d += timedelta(days=1)
    return d


def seed_demo(echo=print) -> None:
    if db.session.scalar(db.select(Employee.id).where(Employee.notes.contains(TAG)).limit(1)):
        echo("Demo data is already loaded — run `flask hr-demo --remove` first to reload it.")
        return

    rng = random.Random(2026)
    today = date.today()
    m0, m1, m2 = _month_start(today, 0), _month_start(today, 1), _month_start(today, 2)
    admin_id = db.session.scalar(db.select(User.id).where(User.role == "admin").order_by(User.id))
    counts = dict.fromkeys(("departments", "designations", "employees", "holidays", "allocations",
                            "salaries", "leave", "attendance", "payroll runs", "payslips"), 0)

    # --- org structure ------------------------------------------------------
    depts = {}
    for name, code, desc in DEPARTMENTS:
        d = db.session.scalar(db.select(Department).where(db.or_(Department.name == name, Department.code == code)))
        if d is None:
            d = Department(name=name, code=code, description=f"{desc} {TAG}")
            db.session.add(d)
            counts["departments"] += 1
        depts[code] = d
    desigs = {}
    for title, code in DESIGNATIONS:
        d = db.session.scalar(db.select(Designation).filter_by(title=title))
        if d is None:
            d = Designation(title=title, department=depts[code], description=TAG)
            db.session.add(d)
            counts["designations"] += 1
        desigs[title] = d

    for day, name, optional in HOLIDAYS:
        if not db.session.scalar(db.select(Holiday.id).filter_by(date=day)):
            db.session.add(Holiday(date=day, name=name, is_optional=optional, note=f"Sample holiday {TAG}"))
            counts["holidays"] += 1
    db.session.flush()

    # --- employees and salaries -----------------------------------------------
    emps = {}
    specs = _employees(today)
    for n, (key, first, last, gender, dept, title, etype, status, joined, exit_, dob, _mgr, basic, has_salary) in enumerate(specs, 1):
        bank, ifsc = BANKS[n % len(BANKS)]
        e = Employee(
            employee_code=f"BB{100 + n}", first_name=first, last_name=last, gender=gender, date_of_birth=dob,
            email=f"{first}.{last}@bossbrand.demo".lower(), phone=f"+91 9{rng.randint(100000000, 999999999)}",
            address=f"{rng.randint(2, 480)}, {rng.choice(CITIES)}",
            emergency_contact_name=f"{rng.choice(('Sunita', 'Rajesh', 'Meena', 'Anil', 'Pooja'))} {last}",
            emergency_contact_phone=f"+91 9{rng.randint(100000000, 999999999)}",
            department=depts[dept], designation=desigs[title], employment_type=etype, status=status,
            date_of_joining=joined, date_of_exit=exit_,
            work_location="Bhiwandi factory" if dept == "PRD" else "Andheri office",
            bank_name=bank, bank_account_no=str(rng.randint(10 ** 11, 10 ** 12 - 1)),
            bank_ifsc=f"{ifsc}0{rng.randint(100000, 999999)}",
            pan="".join(rng.choices("ABCDEFGHJKLMNPQRSTUVWXYZ", k=3)) + "P" + last[0]
                + str(rng.randint(1000, 9999)) + rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ"),
            uan=str(rng.randint(10 ** 11, 10 ** 12 - 1)) if etype in ("full-time", "part-time") else None,
            notes=f"{TAG} Sample employee created by `flask hr-demo`.",
        )
        db.session.add(e)
        emps[key] = e
        counts["employees"] += 1

        if has_salary:
            # Long-standing staff get last year's structure plus an April raise.
            if joined < date(2026, 1, 1):
                db.session.add(SalaryStructure(employee=e, effective_from=max(joined, date(2025, 4, 1)),
                                               note=f"Salary on record {TAG}", **_salary(round(basic * 0.9, -2))))
                db.session.add(SalaryStructure(employee=e, effective_from=date(2026, 4, 1),
                                               note=f"Annual revision 2026 {TAG}", **_salary(basic)))
                counts["salaries"] += 2
            else:
                db.session.add(SalaryStructure(employee=e, effective_from=joined,
                                               note=f"Offer letter {TAG}", **_salary(basic)))
                counts["salaries"] += 1
    db.session.flush()

    for key, *rest in specs:
        mgr = rest[10]
        if mgr:
            emps[key].manager = emps[mgr]
    for code, key in (("SAL", "rohan"), ("PRD", "suresh"), ("DSN", "ananya"), ("ACC", "vikram"), ("OPS", "fatima")):
        if depts[code].head_id is None:
            depts[code].head = emps[key]

    types = {t.code: t for t in db.session.scalars(db.select(LeaveType))}
    for key, code, days, note in (("rohan", "EL", 22, "Carried forward 7 days from 2025"),
                                  ("suresh", "EL", 20, "Carried forward 5 days from 2025"),
                                  ("imran", "CL", 6, "Contract staff — half quota")):
        if code in types:
            db.session.add(LeaveAllocation(employee_id=emps[key].id, leave_type_id=types[code].id, year=today.year,
                                           days=days, note=note))
            counts["allocations"] += 1
    db.session.flush()

    # --- leave ------------------------------------------------------------------
    offs = weekly_off_days()
    hols = holiday_map(m2, today + timedelta(days=90))
    wd = lambda start, n=0: _nth_working(start, n, offs, hols)  # noqa: E731

    plan = (
        # key, type, start, end, half, status, reason, decision note
        ("priya", "CL", wd(m2 + timedelta(days=9)), wd(m2 + timedelta(days=9), 1), False, "approved", "Cousin's wedding in Nashik", None),
        ("manoj", "SL", wd(m2 + timedelta(days=18)), wd(m2 + timedelta(days=18), 2), False, "approved", "Viral fever — doctor's note submitted", "Get well soon"),
        ("imran", "LWP", wd(m2 + timedelta(days=22)), wd(m2 + timedelta(days=22), 1), False, "approved", "Personal work — casual leave used up", "Approved as unpaid"),
        ("deepak", "CL", wd(m2 + timedelta(days=4)), wd(m2 + timedelta(days=4)), False, "approved", "Bank work", None),
        ("kavya", "EL", wd(m1 + timedelta(days=5)), wd(m1 + timedelta(days=5), 4), False, "approved", "Family vacation to Goa", "Hand over open quotes to Priya"),
        ("lakshmi", "CL", wd(m1 + timedelta(days=12)), wd(m1 + timedelta(days=12)), True, "approved", "Parent–teacher meeting", None),
        ("ravi", "LWP", wd(m1 + timedelta(days=26)), wd(m1 + timedelta(days=26)), False, "approved", "Personal", None),
        ("vikram", "CL", wd(m1 + timedelta(days=24)), wd(m1 + timedelta(days=24), 1), False, "rejected", "Short trip", "Month-end closing — please pick another date"),
        ("priya", "CL", wd(m1 + timedelta(days=19)), wd(m1 + timedelta(days=19)), False, "cancelled", "Plans changed", None),
        ("arjun", "SL", wd(max(m0 + timedelta(days=3), emps["arjun"].date_of_joining)), wd(max(m0 + timedelta(days=3), emps["arjun"].date_of_joining)), False, "approved", "Dental appointment", None),
        ("rohan", "EL", wd(today - timedelta(days=1)), wd(today - timedelta(days=1), 3), False, "approved", "Client visit + family time in Bengaluru", "Enjoy — Priya covers key accounts"),
        ("fatima", "SL", wd(today), wd(today), False, "approved", "Unwell — migraine", None),
        ("ananya", "CL", wd(today + timedelta(days=7)), wd(today + timedelta(days=7), 1), False, "pending", "Sister's wedding", None),
        ("manoj", "CL", wd(today + timedelta(days=10)), wd(today + timedelta(days=10)), True, "pending", "Ration card office", None),
        ("suresh", "EL", wd(today + timedelta(days=21)), wd(today + timedelta(days=21), 2), False, "pending", "Hometown visit — Satara", None),
        ("kavya", "CL", wd(today + timedelta(days=3)), wd(today + timedelta(days=3)), False, "pending", "Exit formalities at new employer", None),
    )
    skipped = []
    for key, code, start, end, half, status, reason, note in plan:
        emp, lt = emps[key], types.get(code)
        if lt is None:
            continue
        days, error = check_leave(emp, lt, start, end, half)
        if error and status in ("approved", "pending"):
            skipped.append(f"{emp.full_name} {code}: {error}")
            continue
        asked = datetime.combine(min(start, today) - timedelta(days=rng.randint(2, 9)), time(10, rng.randint(0, 59)))
        db.session.add(LeaveRequest(
            employee=emp, leave_type=lt, start_date=start, end_date=end, half_day=half, days=days,
            reason=reason, status=status, decision_note=note, created_by_id=admin_id, created_at=asked,
            decided_by_id=admin_id if status != "pending" else None,
            decided_at=asked + timedelta(hours=rng.randint(2, 30)) if status != "pending" else None,
        ))
        db.session.flush()
        counts["leave"] += 1

    # --- attendance ----------------------------------------------------------------
    leaves = db.session.scalars(db.select(LeaveRequest).where(LeaveRequest.status == "approved")).all()
    on_leave = {}
    for lr in leaves:
        d = lr.start_date
        while d <= lr.end_date:
            on_leave[(lr.employee_id, d)] = "half-day" if lr.half_day else "on-leave"
            d += timedelta(days=1)

    remote_ok = {"SAL", "DSN", "ACC"}
    marked_today = 0
    d = m2
    while d <= today:
        if d.weekday() in offs:
            d += timedelta(days=1)
            continue
        for key, e in emps.items():
            if not e.employed_on(d):
                continue
            if d == today:  # leave today's register half done
                if marked_today >= 8:
                    continue
                marked_today += 1
            status, cin, cout = None, None, None
            if d in hols:
                status = "holiday"
            elif (e.id, d) in on_leave:
                status = on_leave[(e.id, d)]
                if status == "half-day":
                    cin, cout = time(9, rng.randint(0, 20)), time(13, rng.randint(30, 59))
            else:
                roll = rng.random()
                if roll < 0.02:
                    status = "absent"
                elif roll < 0.04:
                    status = "half-day"
                    cin, cout = time(9, rng.randint(0, 30)), time(13, rng.randint(0, 45))
                elif roll < 0.12 and e.department.code in remote_ok:
                    status = "wfh"
                else:
                    status = "present"
                if status in ("present", "wfh"):
                    if e.employment_type == "part-time":
                        cin, cout = time(10, rng.randint(0, 15)), time(14, rng.randint(0, 30))
                    else:
                        cin = time(9, 0) if rng.random() < 0.15 else time(9 + (rng.random() < 0.25), rng.randint(0, 59))
                        cout = None if d == today else time(18 + (rng.random() < 0.35), rng.randint(0, 59))
            note = None
            if status == "absent":
                note = rng.choice(("No call, no show", "Informed late — unwell", "Train disruption"))
            elif cin and cin >= time(10, 0) and e.employment_type != "part-time":
                note = "Late arrival"
            db.session.add(Attendance(employee_id=e.id, date=d, status=status, check_in=cin, check_out=cout, note=note))
            counts["attendance"] += 1
        d += timedelta(days=1)
    db.session.flush()

    # --- payroll: paid → processed → draft ------------------------------------------
    for month_start, final in ((m2, "paid"), (m1, "processed"), (m0, "draft")):
        if db.session.scalar(db.select(PayrollRun.id).filter_by(year=month_start.year, month=month_start.month)):
            echo(f"  · payroll for {month_start:%B %Y} already exists — left alone")
            continue
        run = PayrollRun(year=month_start.year, month=month_start.month, created_by_id=admin_id,
                         note=f"Sample payroll {TAG}",
                         created_at=datetime.combine(month_start + timedelta(days=27), time(11, 0)))
        db.session.add(run)
        missing = generate_payslips(run)
        if final != "draft":
            if month_start == m1:  # festival bonus last month
                for slip in run.payslips:
                    if slip.employee.employment_type == "full-time":
                        slip.bonus = 5000
                        slip.note = "Diwali bonus"
                        slip.recalculate()
            run.status = final
            run.processed_at = datetime.combine(month_start + timedelta(days=28), time(16, 0))
            if final == "paid":
                run.paid_at = datetime.combine(_month_start(month_start, -1), time(11, 30))
        elif missing:
            echo(f"  · {month_start:%B} draft skips {', '.join(missing)} (no salary set — on purpose, to show the warning)")
        counts["payroll runs"] += 1
        counts["payslips"] += len(run.payslips)

    db.session.commit()
    echo("Added: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
    for s in skipped:
        echo(f"  · skipped leave — {s}")


def remove_demo(echo=print) -> None:
    emp_ids = list(db.session.scalars(db.select(Employee.id).where(Employee.notes.contains(TAG))))
    slips = db.session.execute(db.delete(Payslip).where(Payslip.employee_id.in_(emp_ids))).rowcount if emp_ids else 0
    runs = db.session.execute(db.delete(PayrollRun).where(PayrollRun.note.contains(TAG))).rowcount
    # Leave, attendance, allocations and salaries go with the employee (ON DELETE CASCADE).
    emps = db.session.execute(db.delete(Employee).where(Employee.id.in_(emp_ids))).rowcount if emp_ids else 0
    hols = db.session.execute(db.delete(Holiday).where(Holiday.note.contains(TAG))).rowcount
    in_use = db.select(Employee.designation_id).where(Employee.designation_id.isnot(None))
    desigs = db.session.execute(
        db.delete(Designation).where(Designation.description.contains(TAG), Designation.id.not_in(in_use))
    ).rowcount
    dept_in_use = db.select(Employee.department_id).where(Employee.department_id.isnot(None))
    dept_in_use2 = db.select(Designation.department_id).where(Designation.department_id.isnot(None))
    depts = db.session.execute(
        db.delete(Department).where(Department.description.contains(TAG), Department.id.not_in(dept_in_use),
                                    Department.id.not_in(dept_in_use2))
    ).rowcount
    db.session.commit()
    echo(f"Removed: {emps} employees (with their leave, attendance and salaries), {runs} payroll runs, "
         f"{slips} payslips, {hols} holidays, {desigs} designations, {depts} departments.")
