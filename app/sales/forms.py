import re

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField, DateField, DecimalField, IntegerField, SelectField, StringField, SubmitField, TextAreaField,
)
from wtforms.validators import Email, InputRequired, Length, NumberRange, Optional, ValidationError

from .models import COMPANY_STATUSES, ORDER_STATUSES, PAYMENT_MODE_LABELS, PAYMENT_MODES, label

GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")


def _gstin(form, field):
    if field.data:
        field.data = field.data.strip().upper()
        if not GSTIN_RE.match(field.data):
            raise ValidationError("GSTIN looks wrong — 15 characters, e.g. 29ABCDE1234F1Z5.")


def _pan(form, field):
    if field.data:
        field.data = field.data.strip().upper()
        if not PAN_RE.match(field.data):
            raise ValidationError("PAN looks wrong — e.g. ABCDE1234F.")


def _pincode(form, field):
    if field.data and not re.fullmatch(r"\d{6}", field.data.strip()):
        raise ValidationError("Pincode is 6 digits.")


class CompanyForm(FlaskForm):
    name = StringField("Company name", validators=[InputRequired(), Length(max=200)])
    legal_name = StringField("Legal / billing name", validators=[Optional(), Length(max=200)])
    industry = StringField("Industry", validators=[Optional(), Length(max=120)])
    status = SelectField("Status", choices=[(s, label(s)) for s in COMPANY_STATUSES])
    owner_id = SelectField("Account owner (RM)", coerce=int)
    gstin = StringField("GSTIN", validators=[Optional(), _gstin])
    pan = StringField("PAN", validators=[Optional(), _pan])
    website = StringField("Website", validators=[Optional(), Length(max=255)])
    email = StringField("Accounts email", validators=[Optional(), Email(), Length(max=254)])
    phone = StringField("Office phone", validators=[Optional(), Length(max=20)])
    address = TextAreaField("Billing address", validators=[Optional(), Length(max=1000)])
    city = StringField("City", validators=[Optional(), Length(max=120)])
    state = StringField("State", validators=[Optional(), Length(max=80)])
    pincode = StringField("Pincode", validators=[Optional(), _pincode])
    notes = TextAreaField("Notes", validators=[Optional(), Length(max=5000)])
    submit = SubmitField("Save company")


class OrderForm(FlaskForm):
    """Header fields. Lines are parsed from the repeating rows in the template."""
    company_id = SelectField("Company", coerce=int)
    customer_id = SelectField("Contact person", coerce=int)
    owner_id = SelectField("RM", coerce=int)
    order_date = DateField("Order date", validators=[InputRequired()])
    due_date = DateField("Delivery due", validators=[Optional()])
    customer_po = StringField("Customer PO no.", validators=[Optional(), Length(max=80)])
    ship_name = StringField("Ship to (name)", validators=[Optional(), Length(max=160)])
    ship_phone = StringField("Ship-to phone", validators=[Optional(), Length(max=20)])
    ship_address = TextAreaField("Shipping address", validators=[Optional(), Length(max=1000)])
    ship_city = StringField("City", validators=[Optional(), Length(max=120)])
    ship_state = StringField("State", validators=[Optional(), Length(max=80)])
    ship_pincode = StringField("Pincode", validators=[Optional(), _pincode])
    discount = DecimalField("Discount (₹, before GST)", places=2, default=0, validators=[Optional(), NumberRange(min=0)])
    shipping_charge = DecimalField("Shipping / freight (₹)", places=2, default=0, validators=[Optional(), NumberRange(min=0)])
    notes = TextAreaField("Notes for the customer (printed)", validators=[Optional(), Length(max=2000)])
    internal_notes = TextAreaField("Internal notes", validators=[Optional(), Length(max=5000)])
    submit = SubmitField("Save order")

    def validate_due_date(self, field):
        if field.data and self.order_date.data and field.data < self.order_date.data:
            raise ValidationError("Delivery can't be before the order date.")


class StatusForm(FlaskForm):
    status = SelectField("Move to", choices=[(s, label(s)) for s in ORDER_STATUSES])
    courier = StringField("Courier", validators=[Optional(), Length(max=80)])
    tracking_no = StringField("Tracking / AWB no.", validators=[Optional(), Length(max=80)])
    note = StringField("Note", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Update status")


class PaymentForm(FlaskForm):
    paid_on = DateField("Received on", validators=[InputRequired()])
    amount = DecimalField("Amount (₹)", places=2, validators=[InputRequired(), NumberRange(min=0.01)])
    mode = SelectField("Mode", choices=[(m, PAYMENT_MODE_LABELS[m]) for m in PAYMENT_MODES])
    reference = StringField("UTR / cheque no.", validators=[Optional(), Length(max=80)])
    note = StringField("Note", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Record payment")


class BusinessForm(FlaskForm):
    legal_name = StringField("Legal business name", validators=[Optional(), Length(max=200)])
    gstin = StringField("GSTIN", validators=[Optional(), _gstin])
    pan = StringField("PAN", validators=[Optional(), _pan])
    address = TextAreaField("Registered address", validators=[Optional(), Length(max=1000)])
    city = StringField("City", validators=[Optional(), Length(max=120)])
    state = StringField("State", validators=[Optional(), Length(max=80)])
    pincode = StringField("Pincode", validators=[Optional(), _pincode])
    phone = StringField("Accounts phone", validators=[Optional(), Length(max=20)])
    email = StringField("Accounts email", validators=[Optional(), Email(), Length(max=254)])
    bank_name = StringField("Bank", validators=[Optional(), Length(max=120)])
    bank_account_name = StringField("Account name", validators=[Optional(), Length(max=160)])
    bank_account = StringField("Account number", validators=[Optional(), Length(max=40)])
    bank_ifsc = StringField("IFSC", validators=[Optional(), Length(max=11)])
    upi_id = StringField("UPI ID", validators=[Optional(), Length(max=80)])
    order_prefix = StringField("Order number prefix", validators=[InputRequired(), Length(max=8)])
    default_gst_rate = DecimalField("Default GST %", places=2, validators=[InputRequired(), NumberRange(min=0, max=28)])
    default_due_days = IntegerField("Default delivery time (days)", validators=[InputRequired(), NumberRange(min=1, max=180)])
    payment_terms = TextAreaField("Payment terms (printed)", validators=[Optional(), Length(max=1000)])
    order_terms = TextAreaField("Order terms (printed)", validators=[Optional(), Length(max=2000)])
    submit = SubmitField("Save business details")

    def validate_order_prefix(self, field):
        field.data = (field.data or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{1,8}", field.data):
            raise ValidationError("Letters and digits only, up to 8.")


class ProfileForm(FlaskForm):
    name = StringField("Brand name", validators=[InputRequired(), Length(max=120)])
    descriptor = StringField("Descriptor", validators=[InputRequired(), Length(max=200)])
    tagline = StringField("Tagline", validators=[InputRequired(), Length(max=200)])
    phone = StringField("Phone (as displayed)", validators=[InputRequired(), Length(max=40)])
    whatsapp = StringField("WhatsApp link", validators=[InputRequired(), Length(max=255)])
    email = StringField("Email", validators=[InputRequired(), Email(), Length(max=254)])
    website = StringField("Website", validators=[InputRequired(), Length(max=255)])
    city = StringField("City", validators=[InputRequired(), Length(max=80)])
    region = StringField("State / region", validators=[InputRequired(), Length(max=80)])
    country = StringField("Country", validators=[InputRequired(), Length(max=80)])
    hours = TextAreaField("Business hours", validators=[Optional()], render_kw={"rows": 4})
    handles = TextAreaField("What we do (one per line)", validators=[Optional()], render_kw={"rows": 5})
    socials = TextAreaField("Social links", validators=[Optional()], render_kw={"rows": 6})
    submit = SubmitField("Save website contact details")


class SeoForm(FlaskForm):
    site_title_default = StringField("Default page title", validators=[Optional(), Length(max=120)])
    site_title_template = StringField("Title template", validators=[Optional(), Length(max=60)])
    site_description = TextAreaField("Meta description", validators=[Optional(), Length(max=320)])
    site_keywords = TextAreaField("Keywords", validators=[Optional(), Length(max=500)])
    og_title = StringField("Social share title", validators=[Optional(), Length(max=120)])
    og_description = TextAreaField("Social share description", validators=[Optional(), Length(max=320)])
    twitter_title = StringField("X / Twitter title", validators=[Optional(), Length(max=120)])
    twitter_description = TextAreaField("X / Twitter description", validators=[Optional(), Length(max=320)])
    home_jsonld_description = TextAreaField("Search engine business description", validators=[Optional(), Length(max=320)])
    submit = SubmitField("Save SEO")


class ContentForm(FlaskForm):
    about_is_draft = BooleanField("About page is a draft")
    policies_are_draft = BooleanField("Policies are drafts (awaiting legal review)")
    policy_updated = StringField("Policies 'last updated' label", validators=[Optional(), Length(max=60)])
    projects_are_placeholder = BooleanField("Projects / our work are placeholders")
    stats_are_placeholder = BooleanField("Homepage stats are placeholders")
    clients_are_placeholder = BooleanField("Client logos are placeholders")
    hero_slide_video_title = StringField("Showreel title", validators=[Optional(), Length(max=120)])
    hero_slide_video_label = StringField("Showreel label", validators=[Optional(), Length(max=80)])
    hero_slide_video_blurb = TextAreaField("Showreel blurb", validators=[Optional(), Length(max=300)])
    hero_slide_video_url = StringField("Video URL", validators=[Optional(), Length(max=500)])
    hero_slide_video_poster = StringField("Thumbnail image URL", validators=[Optional(), Length(max=500)])
    hero_slide_video_href = StringField("Link when clicked", validators=[Optional(), Length(max=500)])
    submit = SubmitField("Save website content")


SEO_KEYS = ("site_title_default", "site_title_template", "site_description", "site_keywords", "og_title",
            "og_description", "twitter_title", "twitter_description", "home_jsonld_description")
CONTENT_FLAGS = ("about_is_draft", "policies_are_draft", "projects_are_placeholder", "stats_are_placeholder",
                 "clients_are_placeholder")
CONTENT_TEXT = ("policy_updated", "hero_slide_video_title", "hero_slide_video_label", "hero_slide_video_blurb",
                "hero_slide_video_url", "hero_slide_video_poster", "hero_slide_video_href")
