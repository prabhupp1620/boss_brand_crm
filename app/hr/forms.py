from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    DecimalField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Email, Length, NumberRange, Optional, Regexp

from .models import EMPLOYEE_STATUSES, EMPLOYMENT_TYPES, FIELD_LABELS, GENDERS, label


def _choices(values, blank=None):
    opts = [(v, "On notice" if v == "notice" else label(v)) for v in values]
    return ([("", blank)] if blank else []) + opts


def _money(name):
    return DecimalField(
        FIELD_LABELS[name], places=2, default=0,
        validators=[Optional(), NumberRange(min=0, message="Can't be negative.")],
        render_kw={"step": "0.01", "min": "0"},
    )


class DepartmentForm(FlaskForm):
    name = StringField("Department name", validators=[DataRequired(), Length(max=120)])
    code = StringField("Code", validators=[Optional(), Length(max=20)], render_kw={"placeholder": "e.g. OPS"})
    head_id = SelectField("Head of department", coerce=int, default=0)
    description = StringField("Description", validators=[Optional(), Length(max=255)])
    is_active = BooleanField("Active", default=True)
    submit = SubmitField("Save department")


class DesignationForm(FlaskForm):
    title = StringField("Title", validators=[DataRequired(), Length(max=120)], render_kw={"placeholder": "e.g. Sales Executive"})
    department_id = SelectField("Department", coerce=int, default=0)
    description = StringField("Description", validators=[Optional(), Length(max=255)])
    is_active = BooleanField("Active", default=True)
    submit = SubmitField("Save designation")


class EmployeeForm(FlaskForm):
    first_name = StringField("First name", validators=[DataRequired(), Length(max=80)])
    last_name = StringField("Last name", validators=[Optional(), Length(max=80)])
    gender = SelectField("Gender", choices=_choices(GENDERS, "—"), validators=[Optional()])
    date_of_birth = DateField("Date of birth", validators=[Optional()])
    email = StringField("Work email", validators=[Optional(), Email(), Length(max=190)])
    phone = StringField("Phone", validators=[Optional(), Length(max=30)])
    address = TextAreaField("Address", validators=[Optional(), Length(max=1000)], render_kw={"rows": 2})
    emergency_contact_name = StringField("Emergency contact", validators=[Optional(), Length(max=120)])
    emergency_contact_phone = StringField("Emergency phone", validators=[Optional(), Length(max=30)])

    employee_code = StringField(
        "Employee code", validators=[Optional(), Length(max=20)],
        render_kw={"placeholder": "Auto (EMP0001) if blank"},
    )
    department_id = SelectField("Department", coerce=int, default=0)
    designation_id = SelectField("Designation", coerce=int, default=0)
    manager_id = SelectField("Reports to", coerce=int, default=0)
    employment_type = SelectField("Employment type", choices=_choices(EMPLOYMENT_TYPES), default="full-time")
    status = SelectField("Status", choices=_choices(EMPLOYEE_STATUSES), default="active")
    date_of_joining = DateField("Date of joining", validators=[DataRequired(message="Joining date is required.")])
    date_of_exit = DateField("Last working day", validators=[Optional()])
    work_location = StringField("Work location", validators=[Optional(), Length(max=120)])
    user_id = SelectField("CRM login", coerce=int, default=0)

    bank_name = StringField("Bank name", validators=[Optional(), Length(max=120)])
    bank_account_no = StringField("Account number", validators=[Optional(), Length(max=40)])
    bank_ifsc = StringField("IFSC", validators=[Optional(), Length(max=20)])
    pan = StringField("PAN", validators=[Optional(), Length(max=20)])
    uan = StringField("UAN (PF number)", validators=[Optional(), Length(max=20)])

    notes = TextAreaField("Notes", validators=[Optional(), Length(max=2000)], render_kw={"rows": 3})
    submit = SubmitField("Save employee")

    def validate(self, extra_validators=None):
        ok = super().validate(extra_validators)
        if self.date_of_exit.data and self.date_of_joining.data and self.date_of_exit.data < self.date_of_joining.data:
            self.date_of_exit.errors.append("Must be on or after the joining date.")
            ok = False
        if self.status.data == "exited" and not self.date_of_exit.data:
            self.date_of_exit.errors.append("Set the last working day for an exited employee.")
            ok = False
        return ok


class LeaveTypeForm(FlaskForm):
    name = StringField("Name", validators=[DataRequired(), Length(max=80)], render_kw={"placeholder": "e.g. Casual leave"})
    code = StringField("Code", validators=[DataRequired(), Length(max=10)], render_kw={"placeholder": "e.g. CL"})
    days_per_year = DecimalField(
        "Days per year", places=1, default=0,
        validators=[Optional(), NumberRange(min=0, max=366)], render_kw={"step": "0.5", "min": "0"},
    )
    is_paid = BooleanField("Paid leave", default=True)
    is_active = BooleanField("Active", default=True)
    description = StringField("Description", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Save leave type")


class HolidayForm(FlaskForm):
    name = StringField("Holiday", validators=[DataRequired(), Length(max=120)], render_kw={"placeholder": "e.g. Diwali"})
    date = DateField("Date", validators=[DataRequired()])
    is_optional = BooleanField("Optional holiday (still a working day)")
    note = StringField("Note", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Save holiday")


class LeaveRequestForm(FlaskForm):
    employee_id = SelectField("Employee", coerce=int, validators=[DataRequired(message="Choose an employee.")])
    leave_type_id = SelectField("Leave type", coerce=int, validators=[DataRequired(message="Choose a leave type.")])
    start_date = DateField("From", validators=[DataRequired()])
    end_date = DateField("To", validators=[DataRequired()])
    half_day = BooleanField("Half day")
    reason = TextAreaField("Reason", validators=[Optional(), Length(max=1000)], render_kw={"rows": 3})
    approve_now = BooleanField("Approve immediately")
    submit = SubmitField("Save request")


class AllocationForm(FlaskForm):
    days = DecimalField(
        "Days allocated", places=1,
        validators=[DataRequired(), NumberRange(min=0, max=366)], render_kw={"step": "0.5", "min": "0"},
    )
    note = StringField("Reason for change", validators=[Optional(), Length(max=255)], render_kw={"placeholder": "e.g. Carried forward from last year"})
    submit = SubmitField("Save allocation")


class SalaryForm(FlaskForm):
    employee_id = SelectField("Employee", coerce=int, validators=[DataRequired(message="Choose an employee.")])
    effective_from = DateField("Effective from", validators=[DataRequired()])
    basic = _money("basic")
    hra = _money("hra")
    conveyance = _money("conveyance")
    special_allowance = _money("special_allowance")
    other_allowance = _money("other_allowance")
    pf = _money("pf")
    esi = _money("esi")
    professional_tax = _money("professional_tax")
    tds = _money("tds")
    other_deduction = _money("other_deduction")
    note = StringField("Note", validators=[Optional(), Length(max=255)], render_kw={"placeholder": "e.g. Annual revision 2026"})
    submit = SubmitField("Save salary")


class PayrollRunForm(FlaskForm):
    period = StringField(
        "Month", validators=[DataRequired(), Regexp(r"^\d{4}-(0[1-9]|1[0-2])$", message="Pick a month.")],
        render_kw={"type": "month"},
    )
    note = StringField("Note", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Generate payroll")


class PayslipForm(FlaskForm):
    lop_days = DecimalField(
        "Loss-of-pay days", places=1,
        validators=[Optional(), NumberRange(min=0, max=31)], render_kw={"step": "0.5", "min": "0"},
    )
    bonus = _money("bonus")
    pf = _money("pf")
    esi = _money("esi")
    professional_tax = _money("professional_tax")
    tds = _money("tds")
    other_deduction = _money("other_deduction")
    note = StringField("Note on payslip", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Save payslip")
