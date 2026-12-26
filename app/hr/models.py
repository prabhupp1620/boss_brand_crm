"""HR module tables: people, leave, attendance and payroll.

Every table is prefixed `hr_` so it can never collide with the website's own
tables in the shared `boss_brand` database.
"""
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from ..extensions import db

EMPLOYMENT_TYPES = ("full-time", "part-time", "contract", "intern")
EMPLOYEE_STATUSES = ("probation", "active", "notice", "exited")
CURRENT_STATUSES = ("probation", "active", "notice")
GENDERS = ("male", "female", "other")
LEAVE_STATUSES = ("pending", "approved", "rejected", "cancelled")
ATTENDANCE_STATUSES = ("present", "wfh", "half-day", "absent", "on-leave", "holiday", "weekly-off")
PAYROLL_STATUSES = ("draft", "processed", "paid")

EARNING_FIELDS = ("basic", "hra", "conveyance", "special_allowance", "other_allowance")
DEDUCTION_FIELDS = ("pf", "esi", "professional_tax", "tds", "other_deduction")
FIELD_LABELS = {
    "basic": "Basic",
    "hra": "House rent allowance",
    "conveyance": "Conveyance",
    "special_allowance": "Special allowance",
    "other_allowance": "Other allowance",
    "bonus": "Bonus / incentive",
    "pf": "Provident fund",
    "esi": "ESI",
    "professional_tax": "Professional tax",
    "tds": "TDS (income tax)",
    "other_deduction": "Other deduction",
    "lop_deduction": "Loss of pay",
}

PAISE = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(value or 0).quantize(PAISE, rounding=ROUND_HALF_UP)


def label(value: str | None) -> str:
    return (value or "").replace("-", " ").replace("_", " ").title()


def _money_col():
    return db.Column(db.Numeric(12, 2), nullable=False, default=0)


class Department(db.Model):
    __tablename__ = "hr_departments"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    code = db.Column(db.String(20), unique=True)
    description = db.Column(db.String(255))
    # Circular with hr_employees.department_id, so the FK is added after both
    # tables exist.
    head_id = db.Column(
        db.Integer,
        db.ForeignKey("hr_employees.id", use_alter=True, name="fk_hr_departments_head", ondelete="SET NULL"),
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    head = db.relationship("Employee", foreign_keys=[head_id], post_update=True)


class Designation(db.Model):
    __tablename__ = "hr_designations"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), unique=True, nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("hr_departments.id", ondelete="SET NULL"))
    description = db.Column(db.String(255))
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    department = db.relationship("Department")


class Employee(db.Model):
    __tablename__ = "hr_employees"

    id = db.Column(db.Integer, primary_key=True)
    employee_code = db.Column(db.String(20), unique=True)

    # personal
    first_name = db.Column(db.String(80), nullable=False)
    last_name = db.Column(db.String(80))
    gender = db.Column(db.String(10))
    date_of_birth = db.Column(db.Date)
    email = db.Column(db.String(190), unique=True)
    phone = db.Column(db.String(30))
    address = db.Column(db.Text)
    emergency_contact_name = db.Column(db.String(120))
    emergency_contact_phone = db.Column(db.String(30))

    # job
    department_id = db.Column(db.Integer, db.ForeignKey("hr_departments.id", ondelete="SET NULL"), index=True)
    designation_id = db.Column(db.Integer, db.ForeignKey("hr_designations.id", ondelete="SET NULL"))
    manager_id = db.Column(db.Integer, db.ForeignKey("hr_employees.id", ondelete="SET NULL"))
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), unique=True)
    employment_type = db.Column(db.String(20), nullable=False, default="full-time")
    status = db.Column(db.String(20), nullable=False, default="active", index=True)
    date_of_joining = db.Column(db.Date, nullable=False)
    date_of_exit = db.Column(db.Date)
    work_location = db.Column(db.String(120))

    # bank & statutory
    bank_name = db.Column(db.String(120))
    bank_account_no = db.Column(db.String(40))
    bank_ifsc = db.Column(db.String(20))
    pan = db.Column(db.String(20))
    uan = db.Column(db.String(20))

    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    department = db.relationship("Department", foreign_keys=[department_id])
    designation = db.relationship("Designation")
    manager = db.relationship("Employee", remote_side=[id], foreign_keys=[manager_id])
    user = db.relationship("User")

    @property
    def full_name(self) -> str:
        return " ".join(p for p in (self.first_name, self.last_name) if p)

    @property
    def initials(self) -> str:
        first = (self.first_name or "?")[0]
        last = (self.last_name or "")[:1]
        return (first + last).upper() if last else (self.first_name or "?")[:2].upper()

    @property
    def is_current(self) -> bool:
        return self.status in CURRENT_STATUSES

    @property
    def status_label(self) -> str:
        return "On notice" if self.status == "notice" else label(self.status)

    @property
    def type_label(self) -> str:
        return label(self.employment_type)

    @property
    def masked_account(self) -> str:
        acc = self.bank_account_no or ""
        return ("•••• " + acc[-4:]) if len(acc) > 4 else acc

    @property
    def tenure_label(self) -> str:
        if not self.date_of_joining:
            return "—"
        end = self.date_of_exit or date.today()
        months = (end.year - self.date_of_joining.year) * 12 + end.month - self.date_of_joining.month
        if end.day < self.date_of_joining.day:
            months -= 1
        if months < 1:
            return "New joiner"
        years, months = divmod(months, 12)
        parts = []
        if years:
            parts.append(f"{years} yr" + ("s" if years > 1 else ""))
        if months:
            parts.append(f"{months} mo")
        return " ".join(parts)

    def employed_on(self, day: date) -> bool:
        return self.date_of_joining <= day and (self.date_of_exit is None or self.date_of_exit >= day)

    def __repr__(self) -> str:
        return f"<Employee {self.employee_code} {self.full_name}>"


class Holiday(db.Model):
    __tablename__ = "hr_holidays"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    date = db.Column(db.Date, unique=True, nullable=False)
    # Optional (restricted) holidays are listed but still count as working days.
    is_optional = db.Column(db.Boolean, nullable=False, default=False)
    note = db.Column(db.String(255))


class LeaveType(db.Model):
    __tablename__ = "hr_leave_types"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    code = db.Column(db.String(10), unique=True, nullable=False)
    days_per_year = db.Column(db.Numeric(5, 1), nullable=False, default=0)
    # Unpaid leave has no balance and is deducted from salary as loss of pay.
    is_paid = db.Column(db.Boolean, nullable=False, default=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    description = db.Column(db.String(255))


class LeaveAllocation(db.Model):
    """Per-employee override of a leave type's yearly quota."""

    __tablename__ = "hr_leave_allocations"
    __table_args__ = (db.UniqueConstraint("employee_id", "leave_type_id", "year", name="uq_hr_leave_alloc"),)

    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False)
    leave_type_id = db.Column(db.Integer, db.ForeignKey("hr_leave_types.id", ondelete="CASCADE"), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    days = db.Column(db.Numeric(5, 1), nullable=False)
    note = db.Column(db.String(255))


class LeaveRequest(db.Model):
    __tablename__ = "hr_leave_requests"

    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    leave_type_id = db.Column(db.Integer, db.ForeignKey("hr_leave_types.id"), nullable=False)
    start_date = db.Column(db.Date, nullable=False, index=True)
    end_date = db.Column(db.Date, nullable=False)
    half_day = db.Column(db.Boolean, nullable=False, default=False)
    # Working days only — weekly offs and holidays inside the range are skipped.
    days = db.Column(db.Numeric(5, 1), nullable=False)
    reason = db.Column(db.Text)
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    decision_note = db.Column(db.String(255))
    decided_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    decided_at = db.Column(db.DateTime)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    employee = db.relationship("Employee")
    leave_type = db.relationship("LeaveType")
    decided_by = db.relationship("User", foreign_keys=[decided_by_id])
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    @property
    def status_label(self) -> str:
        return label(self.status)

    @property
    def range_label(self) -> str:
        if self.start_date == self.end_date:
            return self.start_date.strftime("%d %b %Y") + (" (half day)" if self.half_day else "")
        if self.start_date.year == self.end_date.year:
            return f"{self.start_date.strftime('%d %b')} – {self.end_date.strftime('%d %b %Y')}"
        return f"{self.start_date.strftime('%d %b %Y')} – {self.end_date.strftime('%d %b %Y')}"


class Attendance(db.Model):
    __tablename__ = "hr_attendance"
    __table_args__ = (db.UniqueConstraint("employee_id", "date", name="uq_hr_attendance_day"),)

    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False)
    date = db.Column(db.Date, nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False)
    check_in = db.Column(db.Time)
    check_out = db.Column(db.Time)
    note = db.Column(db.String(255))
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class SalaryStructure(db.Model):
    """Monthly salary, effective from a date. A raise is a new row, so history is kept."""

    __tablename__ = "hr_salary_structures"

    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("hr_employees.id", ondelete="CASCADE"), nullable=False, index=True)
    effective_from = db.Column(db.Date, nullable=False)

    basic = _money_col()
    hra = _money_col()
    conveyance = _money_col()
    special_allowance = _money_col()
    other_allowance = _money_col()

    pf = _money_col()
    esi = _money_col()
    professional_tax = _money_col()
    tds = _money_col()
    other_deduction = _money_col()

    note = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    employee = db.relationship("Employee")

    @property
    def gross(self) -> Decimal:
        return money(sum(Decimal(getattr(self, f) or 0) for f in EARNING_FIELDS))

    @property
    def total_deductions(self) -> Decimal:
        return money(sum(Decimal(getattr(self, f) or 0) for f in DEDUCTION_FIELDS))

    @property
    def net(self) -> Decimal:
        return self.gross - self.total_deductions

    @property
    def ctc_annual(self) -> Decimal:
        return self.gross * 12


class PayrollRun(db.Model):
    __tablename__ = "hr_payroll_runs"
    __table_args__ = (db.UniqueConstraint("year", "month", name="uq_hr_payroll_period"),)

    id = db.Column(db.Integer, primary_key=True)
    year = db.Column(db.Integer, nullable=False)
    month = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="draft")
    note = db.Column(db.String(255))
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    processed_at = db.Column(db.DateTime)
    paid_at = db.Column(db.DateTime)

    created_by = db.relationship("User")
    payslips = db.relationship(
        "Payslip", back_populates="run", cascade="all, delete-orphan", order_by="Payslip.id"
    )

    @property
    def period_label(self) -> str:
        return date(self.year, self.month, 1).strftime("%B %Y")

    @property
    def status_label(self) -> str:
        return label(self.status)

    @property
    def is_editable(self) -> bool:
        return self.status == "draft"

    def total(self, field: str) -> Decimal:
        return money(sum(Decimal(getattr(p, field) or 0) for p in self.payslips))


class Payslip(db.Model):
    __tablename__ = "hr_payslips"
    __table_args__ = (db.UniqueConstraint("run_id", "employee_id", name="uq_hr_payslip"),)

    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey("hr_payroll_runs.id", ondelete="CASCADE"), nullable=False)
    # No cascade: an employee with payroll history cannot be deleted.
    employee_id = db.Column(db.Integer, db.ForeignKey("hr_employees.id"), nullable=False, index=True)

    days_in_month = db.Column(db.Integer, nullable=False)
    lop_days = db.Column(db.Numeric(5, 1), nullable=False, default=0)
    paid_days = db.Column(db.Numeric(5, 1), nullable=False, default=0)

    basic = _money_col()
    hra = _money_col()
    conveyance = _money_col()
    special_allowance = _money_col()
    other_allowance = _money_col()
    bonus = _money_col()

    pf = _money_col()
    esi = _money_col()
    professional_tax = _money_col()
    tds = _money_col()
    other_deduction = _money_col()
    lop_deduction = _money_col()

    gross = _money_col()
    total_deductions = _money_col()
    net_pay = _money_col()
    note = db.Column(db.String(255))

    run = db.relationship("PayrollRun", back_populates="payslips")
    employee = db.relationship("Employee")

    @property
    def fixed_earnings(self) -> Decimal:
        return money(sum(Decimal(getattr(self, f) or 0) for f in EARNING_FIELDS))

    def recalculate(self) -> None:
        """Earnings are stored at the full monthly rate; unpaid days come off as loss of pay."""
        dim = Decimal(self.days_in_month or 1)
        lop = min(max(Decimal(self.lop_days or 0), Decimal(0)), dim)
        self.lop_days = lop
        self.paid_days = dim - lop
        self.lop_deduction = money(self.fixed_earnings * lop / dim)
        self.gross = money(self.fixed_earnings + Decimal(self.bonus or 0))
        self.total_deductions = money(
            sum(Decimal(getattr(self, f) or 0) for f in DEDUCTION_FIELDS) + self.lop_deduction
        )
        self.net_pay = self.gross - self.total_deductions
