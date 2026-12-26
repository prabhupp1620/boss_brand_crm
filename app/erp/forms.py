from flask_wtf import FlaskForm
from wtforms import (
    BooleanField, DateField, DecimalField, IntegerField, SelectField, StringField, SubmitField, TextAreaField,
)
from wtforms.validators import Email, InputRequired, Length, NumberRange, Optional, Regexp

from ..sales.forms import _gstin, _pan, _pincode
from ..sales.models import PAYMENT_MODE_LABELS, PAYMENT_MODES
from .models import ITEM_KIND_LABELS, ITEM_KINDS, SUPPLIER_CATEGORIES, UNITS


class WarehouseForm(FlaskForm):
    code = StringField("Code", validators=[InputRequired(), Length(max=12),
                                           Regexp(r"^[A-Za-z0-9-]+$", message="Letters, digits and dashes only.")],
                       render_kw={"placeholder": "BLR-MAIN"})
    name = StringField("Name", validators=[InputRequired(), Length(max=120)])
    address = TextAreaField("Address", validators=[Optional()], render_kw={"rows": 2})
    notes = StringField("Notes", validators=[Optional(), Length(max=255)])
    is_default = BooleanField("Default warehouse")
    is_active = BooleanField("Active", default=True)
    submit = SubmitField("Save warehouse")


class ItemForm(FlaskForm):
    sku = StringField("SKU", validators=[InputRequired(), Length(max=60),
                                         Regexp(r"^[A-Za-z0-9._/-]+$", message="Letters, digits and . _ / - only.")],
                      render_kw={"placeholder": "RN-180-BLK-M"})
    name = StringField("Name", validators=[InputRequired(), Length(max=200)],
                       render_kw={"placeholder": "Round neck tee 180 GSM"})
    kind = SelectField("Type", choices=[(k, ITEM_KIND_LABELS[k]) for k in ITEM_KINDS])
    unit = SelectField("Unit", choices=[(u, u) for u in UNITS])
    colour = StringField("Colour", validators=[Optional(), Length(max=80)])
    size = StringField("Size", validators=[Optional(), Length(max=20)])
    product_id = SelectField("Website product", coerce=int)
    supplier_id = SelectField("Usual supplier", coerce=int)
    hsn = StringField("HSN code", validators=[Optional(), Length(max=10)])
    gst_rate = DecimalField("GST % (purchase)", places=2, default=5, validators=[InputRequired(), NumberRange(min=0, max=28)])
    reorder_level = DecimalField("Reorder level", places=3, default=0, validators=[Optional(), NumberRange(min=0)])
    reorder_qty = DecimalField("Reorder quantity", places=3, default=0, validators=[Optional(), NumberRange(min=0)])
    opening_qty = DecimalField("Opening stock", places=3, validators=[Optional(), NumberRange(min=0)])
    opening_cost = DecimalField("Opening cost / unit (₹)", places=2, validators=[Optional(), NumberRange(min=0)])
    opening_warehouse = SelectField("Opening stock in", coerce=int)
    notes = TextAreaField("Notes", validators=[Optional()], render_kw={"rows": 2})
    is_active = BooleanField("Active", default=True)
    submit = SubmitField("Save item")


class AdjustForm(FlaskForm):
    warehouse_id = SelectField("Warehouse", coerce=int)
    mode = SelectField("Adjustment", choices=[("add", "Add stock"), ("remove", "Remove (damaged, lost, samples)"),
                                              ("set", "Set to counted quantity")])
    amount = DecimalField("Quantity", places=3, validators=[InputRequired(), NumberRange(min=0)])
    note = StringField("Reason", validators=[InputRequired(message="Say why — it goes in the stock ledger."),
                                             Length(max=255)])
    submit = SubmitField("Adjust")


class TransferForm(FlaskForm):
    from_id = SelectField("From", coerce=int)
    to_id = SelectField("To", coerce=int)
    amount = DecimalField("Quantity", places=3, validators=[InputRequired(), NumberRange(min=0.001)])
    note = StringField("Note", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Transfer")


class ReserveForm(FlaskForm):
    item_id = SelectField("Item", coerce=int)
    warehouse_id = SelectField("From", coerce=int)
    amount = DecimalField("Quantity", places=3, validators=[InputRequired(), NumberRange(min=0.001)])
    note = StringField("Note", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Reserve")


class SupplierForm(FlaskForm):
    name = StringField("Supplier name", validators=[InputRequired(), Length(max=200)])
    category = SelectField("Supplies", choices=[(c, c.title()) for c in SUPPLIER_CATEGORIES])
    contact_person = StringField("Contact person", validators=[Optional(), Length(max=120)])
    phone = StringField("Phone", validators=[Optional(), Length(max=20)])
    email = StringField("Email", validators=[Optional(), Email(), Length(max=254)])
    gstin = StringField("GSTIN", validators=[Optional(), _gstin])
    pan = StringField("PAN", validators=[Optional(), _pan])
    address = TextAreaField("Address", validators=[Optional()], render_kw={"rows": 2})
    city = StringField("City", validators=[Optional(), Length(max=120)])
    state = StringField("State", validators=[Optional(), Length(max=80)])
    pincode = StringField("Pincode", validators=[Optional(), _pincode])
    payment_terms_days = IntegerField("Payment terms (days)", default=30, validators=[InputRequired(), NumberRange(min=0, max=365)])
    bank_name = StringField("Bank", validators=[Optional(), Length(max=120)])
    bank_account = StringField("Account number", validators=[Optional(), Length(max=30)])
    bank_ifsc = StringField("IFSC", validators=[Optional(), Regexp(r"^[A-Za-z]{4}0[A-Za-z0-9]{6}$", message="IFSC is 11 characters, e.g. HDFC0001234.")])
    notes = TextAreaField("Notes", validators=[Optional()], render_kw={"rows": 2})
    is_active = BooleanField("Active", default=True)
    submit = SubmitField("Save supplier")


class PurchaseOrderForm(FlaskForm):
    supplier_id = SelectField("Supplier", coerce=int, validators=[NumberRange(min=1, message="Pick a supplier.")])
    warehouse_id = SelectField("Deliver to", coerce=int)
    sales_order_id = SelectField("For sales order", coerce=int)
    order_date = DateField("PO date", validators=[InputRequired()])
    expected_date = DateField("Expected delivery", validators=[Optional()])
    shipping_charge = DecimalField("Freight (₹)", places=2, default=0, validators=[Optional(), NumberRange(min=0)])
    notes = TextAreaField("Notes printed on the PO", validators=[Optional()], render_kw={"rows": 2})
    internal_notes = TextAreaField("Internal notes", validators=[Optional()], render_kw={"rows": 2})
    submit = SubmitField("Save purchase order")


class ReceiveForm(FlaskForm):
    received_on = DateField("Received on", validators=[InputRequired()])
    warehouse_id = SelectField("Into warehouse", coerce=int)
    supplier_invoice_no = StringField("Supplier invoice / challan no.", validators=[Optional(), Length(max=60)])
    note = StringField("Note", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Post goods receipt")


class BillForm(FlaskForm):
    supplier_id = SelectField("Supplier", coerce=int, validators=[NumberRange(min=1, message="Pick a supplier.")])
    bill_no = StringField("Supplier's bill no.", validators=[InputRequired(), Length(max=60)])
    bill_date = DateField("Bill date", validators=[InputRequired()])
    due_date = DateField("Due date", validators=[Optional()])
    taxable = DecimalField("Taxable value (₹)", places=2, validators=[InputRequired(), NumberRange(min=0)])
    tax = DecimalField("GST (₹)", places=2, default=0, validators=[Optional(), NumberRange(min=0)])
    other_charges = DecimalField("Freight / other (₹)", places=2, default=0, validators=[Optional(), NumberRange(min=0)])
    notes = StringField("Notes", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Save bill")


class BillFromReceiptForm(FlaskForm):
    bill_no = StringField("Supplier's bill no.", validators=[InputRequired(), Length(max=60)])
    bill_date = DateField("Bill date", validators=[InputRequired()])
    other_charges = DecimalField("Freight / other (₹)", places=2, default=0, validators=[Optional(), NumberRange(min=0)])
    submit = SubmitField("Record bill")


class BillPaymentForm(FlaskForm):
    paid_on = DateField("Paid on", validators=[InputRequired()])
    amount = DecimalField("Amount (₹)", places=2, validators=[InputRequired(), NumberRange(min=0.01)])
    mode = SelectField("Mode", choices=[(m, PAYMENT_MODE_LABELS[m]) for m in PAYMENT_MODES])
    reference = StringField("UTR / cheque no.", validators=[Optional(), Length(max=80)])
    note = StringField("Note", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Record payment")
