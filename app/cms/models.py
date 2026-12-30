"""Website content tables, as the CRM sees them.

Every table here except `cms_change_log` belongs to the website and is created
by the API (boss_brand_apis); the CRM only edits rows. Columns mirror the live
schema exactly — don't add one here without an API migration to match.
"""
from datetime import datetime

from ..extensions import db

GARMENTS = ("round-neck", "full-sleeve", "oversized", "polo", "hoodie", "sweatshirt", "jacket", "formal-shirt",
            "cap", "tote", "mug", "bottle", "kit-box")

# Icons the website can draw for a content card (src/lib/icons.ts on the website).
ICONS = ("BadgeCheck", "Boxes", "ClipboardCheck", "Clock3", "Factory", "FileText", "Handshake", "PaintBucket",
         "Package", "PackageCheck", "Repeat", "Ruler", "Scissors", "ShieldCheck", "Shirt", "Sparkles", "Truck")

REVIEW_STATUSES = ("pending", "published", "rejected", "spam")


class PageSection(db.Model):
    __tablename__ = "page_sections"

    key = db.Column("key", db.String(80), primary_key=True)
    eyebrow = db.Column(db.String(120))
    title = db.Column(db.String(255), nullable=False)
    highlight = db.Column(db.String(255))
    description = db.Column(db.Text)
    cta_label = db.Column(db.String(80))
    cta_href = db.Column(db.String(255))
    note = db.Column(db.String(255))
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    @property
    def id(self):  # the generic views address every row by .id
        return self.key


class ContentBlock(db.Model):
    __tablename__ = "content_blocks"

    id = db.Column(db.Integer, primary_key=True)
    section = db.Column(db.String(80), nullable=False, index=True)
    icon = db.Column(db.String(60))
    title = db.Column(db.String(160))
    body = db.Column(db.Text)
    # Optional tile background (sql: 2026_12_04_content_block_image). The
    # website shows it faded behind the text; blank = icon/abstract backdrop.
    image_url = db.Column(db.String(512))
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Faq(db.Model):
    __tablename__ = "faqs"

    id = db.Column(db.Integer, primary_key=True)
    page = db.Column(db.String(60), nullable=False, index=True)
    question = db.Column(db.String(255), nullable=False)
    answer = db.Column(db.Text, nullable=False)
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Capability(db.Model):
    __tablename__ = "capabilities"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(60), unique=True, nullable=False)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    highlights = db.Column(db.JSON, nullable=False)
    compare_moq = db.Column(db.String(60), nullable=False)
    compare_lead_time = db.Column(db.String(60), nullable=False)
    compare_risk = db.Column(db.String(120), nullable=False)
    compare_best_for = db.Column(db.String(120), nullable=False)
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class ProcessStep(db.Model):
    __tablename__ = "process_steps"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(10), unique=True, nullable=False)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    duration = db.Column(db.String(60), nullable=False)
    start_day = db.Column(db.SmallInteger, nullable=False)
    end_day = db.Column(db.SmallInteger, nullable=False)
    output = db.Column(db.String(200), nullable=False)
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Industry(db.Model):
    __tablename__ = "industries"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(60), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    garment = db.Column(db.String(20), nullable=False)
    needs = db.Column(db.JSON, nullable=False)
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Solution(db.Model):
    __tablename__ = "solutions"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(60), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    outcome = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=False)
    includes = db.Column(db.JSON, nullable=False)
    best_for = db.Column(db.JSON, nullable=False)
    draws = db.Column(db.JSON, nullable=False)
    garments = db.Column(db.JSON, nullable=False)
    cta_label = db.Column(db.String(80), nullable=False)
    cta_href = db.Column(db.String(255), nullable=False)
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Project(db.Model):
    __tablename__ = "projects"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False)
    client = db.Column(db.String(160), nullable=False)
    sector = db.Column(db.String(60), nullable=False, index=True)
    requirement = db.Column(db.Text, nullable=False)
    products = db.Column(db.String(255), nullable=False)
    quantity = db.Column(db.String(80), nullable=False)
    customization = db.Column(db.String(160), nullable=False)
    result = db.Column(db.Text, nullable=False)
    garment = db.Column(db.String(20), nullable=False)
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Policy(db.Model):
    __tablename__ = "policies"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(80), unique=True, nullable=False)
    title = db.Column(db.String(160), nullable=False)
    summary = db.Column(db.Text, nullable=False)
    sections = db.Column(db.JSON, nullable=False)
    disclaimer = db.Column(db.JSON)
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_draft = db.Column(db.Boolean, nullable=False, default=True)
    updated_label = db.Column(db.String(60))


class NavItem(db.Model):
    __tablename__ = "nav_items"

    id = db.Column(db.Integer, primary_key=True)
    menu = db.Column(db.String(10), nullable=False, index=True)  # primary | footer
    label = db.Column(db.String(80), nullable=False)
    href = db.Column(db.String(255))
    panel = db.Column(db.JSON)
    pending = db.Column(db.Boolean, nullable=False, default=False)
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Review(db.Model):
    __tablename__ = "reviews"

    id = db.Column(db.Integer, primary_key=True)
    reference = db.Column(db.String(20), unique=True, nullable=False)
    name = db.Column(db.String(160), nullable=False)
    company = db.Column(db.String(200))
    city = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(254), nullable=False)
    product_id = db.Column(db.Integer)
    product_label = db.Column(db.String(200), nullable=False)
    quantity = db.Column(db.Integer)
    purpose = db.Column(db.String(120))
    rating = db.Column(db.SmallInteger, nullable=False)
    body = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(10), nullable=False, default="pending")
    status_note = db.Column(db.String(255))
    published_at = db.Column(db.DateTime)
    order_reference = db.Column(db.String(20))
    is_verified = db.Column(db.Boolean, nullable=False, default=False)
    ip_address = db.Column(db.String(45))
    user_agent = db.Column(db.String(512))
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)


class ChangeLog(db.Model):
    """Who changed which piece of website copy, and from what to what.

    CRM-owned (created by `flask cms-init`). `changes` holds {field: [old, new]}
    for edits and the whole row for creates/deletes, so a bad edit can be put
    back by hand from the history page.
    """
    __tablename__ = "cms_change_log"

    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), index=True)
    user_name = db.Column(db.String(120))
    resource = db.Column(db.String(30), nullable=False, index=True)
    record_key = db.Column(db.String(80), nullable=False)
    label = db.Column(db.String(255))
    action = db.Column(db.String(12), nullable=False)  # create | update | delete | show | hide | move | status
    changes = db.Column(db.JSON)

    user = db.relationship("User")

    __table_args__ = (db.Index("ix_cms_change_log_record", "resource", "record_key"),)
