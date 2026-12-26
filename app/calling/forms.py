from flask_wtf import FlaskForm
from wtforms import BooleanField, DateTimeLocalField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import Email, InputRequired, Length, Optional, ValidationError

from .models import CALL_OUTCOMES, CUSTOMER_STAGES, FOLLOWUP_KINDS, label
from .phone import phone_key

DT_FORMAT = "%Y-%m-%dT%H:%M"


def _phone(form, field):
    if field.data and not phone_key(field.data):
        raise ValidationError("Enter a valid phone number (at least 8 digits).")


class CustomerForm(FlaskForm):
    name = StringField("Name", validators=[InputRequired(), Length(max=160)])
    company = StringField("Company", validators=[Optional(), Length(max=200)])
    phone = StringField("Phone", validators=[Optional(), _phone])
    email = StringField("Email", validators=[Optional(), Email(), Length(max=254)])
    city = StringField("City", validators=[Optional(), Length(max=120)])
    state = StringField("State", validators=[Optional(), Length(max=80)])
    language = StringField("Preferred language", validators=[Optional(), Length(max=40)])
    stage = SelectField("Stage", choices=[(s, label(s)) for s in CUSTOMER_STAGES])
    notes = TextAreaField("Notes", validators=[Optional(), Length(max=5000)])
    submit = SubmitField("Save customer")


class DispositionForm(FlaskForm):
    outcome = SelectField("Call outcome", choices=[("", "— choose —")] + [(o, label(o)) for o in CALL_OUTCOMES],
                          validators=[InputRequired(message="Pick an outcome.")])
    stage = SelectField("Customer stage", choices=[(s, label(s)) for s in CUSTOMER_STAGES])
    notes = TextAreaField("Call notes", validators=[Optional(), Length(max=5000)])
    followup_at = DateTimeLocalField("Schedule follow-up", format=DT_FORMAT, validators=[Optional()])
    followup_note = StringField("Follow-up note", validators=[Optional(), Length(max=255)])
    close_open = BooleanField("Close this customer's open follow-ups", default=True)
    submit = SubmitField("Save outcome")


class FollowUpForm(FlaskForm):
    due_at = DateTimeLocalField("When", format=DT_FORMAT, validators=[InputRequired()])
    kind = SelectField("Type", choices=[(k, label(k)) for k in FOLLOWUP_KINDS])
    note = StringField("Note", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Add follow-up")


class CliNumberForm(FlaskForm):
    number = StringField("Caller ID number", validators=[InputRequired(), _phone])
    label = StringField("Label", validators=[InputRequired(), Length(max=80)])
    provider_ref = StringField("Doocti campaign / DID id", validators=[Optional(), Length(max=80)])
    is_default = BooleanField("Default for RMs without their own number")
    is_active = BooleanField("Active", default=True)
    notes = StringField("Notes", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Save number")


class AgentForm(FlaskForm):
    user_id = SelectField("CRM user (RM)", coerce=int, validators=[InputRequired()])
    agent_number = StringField("RM phone (rings first)", validators=[InputRequired(), _phone])
    provider_agent_id = StringField("Doocti user / extension id", validators=[Optional(), Length(max=80)])
    cli_id = SelectField("Caller ID shown to customers", coerce=int)
    is_active = BooleanField("Can make calls", default=True)
    submit = SubmitField("Save agent")
