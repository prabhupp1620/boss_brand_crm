"""CRM business settings (crm_settings) and the website's own settings tables.

The website reads `company_profile`, `site_settings` and `site_stats` directly,
so edits here go live on the site. Those tables belong to the website, so they
are read and written with plain SQL rather than declared as models here.
"""
import json

from ..extensions import db
from .models import AppSetting

BUSINESS_DEFAULTS = {
    "legal_name": "", "gstin": "", "pan": "", "address": "", "city": "", "state": "Karnataka", "pincode": "",
    "phone": "", "email": "",
    "bank_name": "", "bank_account_name": "", "bank_account": "", "bank_ifsc": "", "upi_id": "",
    "order_prefix": "BB", "default_gst_rate": "5", "default_due_days": "14",
    "payment_terms": "50% advance with the purchase order, balance before dispatch.",
    "order_terms": "Colours may vary slightly from screen. Quantities may vary ±3% on bulk runs. "
                   "Goods once branded cannot be returned.",
}


def business() -> dict:
    stored = {}
    try:
        stored = {s.key: s.value for s in db.session.scalars(db.select(AppSetting))}
    except Exception:
        db.session.rollback()
    return {**BUSINESS_DEFAULTS, **{k: v for k, v in stored.items() if v is not None}}


def save_business(values: dict):
    for key in BUSINESS_DEFAULTS:
        if key in values:
            row = db.session.get(AppSetting, key) or AppSetting(key=key)
            row.value = (values[key] or "").strip()
            db.session.add(row)
    db.session.commit()


# --------------------------------------------------------------------------- website tables

def _table_exists(name) -> bool:
    return bool(db.session.execute(db.text("SHOW TABLES LIKE :n"), {"n": name}).first())


def website_tables() -> dict:
    return {t: _table_exists(t) for t in ("company_profile", "site_settings", "site_stats")}


def _loads(raw, default):
    try:
        value = json.loads(raw) if raw else default
        return value if isinstance(value, type(default)) else default
    except (TypeError, ValueError):
        return default


def company_profile():
    row = db.session.execute(db.text("SELECT * FROM company_profile ORDER BY id LIMIT 1")).mappings().first()
    if not row:
        return None
    p = dict(row)
    p["hours_list"] = _loads(p.get("hours"), [])
    p["handles_list"] = _loads(p.get("handles"), [])
    p["socials_list"] = _loads(p.get("socials"), [])
    return p


PROFILE_FIELDS = ("name", "descriptor", "tagline", "phone", "whatsapp", "email", "website", "city", "region", "country")


def save_company_profile(values: dict, hours, handles, socials):
    from ..calling.phone import digits

    params = {f: (values.get(f) or "").strip() for f in PROFILE_FIELDS}
    d = digits(params["phone"])
    params["phone_raw"] = ("+91" + d[-10:]) if len(d) >= 10 else params["phone"]
    params["hours"] = json.dumps(hours, ensure_ascii=False)
    params["handles"] = json.dumps(handles, ensure_ascii=False)
    params["socials"] = json.dumps(socials, ensure_ascii=False)
    sets = ", ".join(f"`{k}` = :{k}" for k in params)
    exists = db.session.execute(db.text("SELECT id FROM company_profile ORDER BY id LIMIT 1")).first()
    if exists:
        params["id"] = exists[0]
        db.session.execute(db.text(f"UPDATE company_profile SET {sets} WHERE id = :id"), params)
    else:
        cols = ", ".join(f"`{k}`" for k in params)
        vals = ", ".join(f":{k}" for k in params)
        db.session.execute(db.text(f"INSERT INTO company_profile (id, {cols}) VALUES (1, {vals})"), params)
    db.session.commit()


def site_settings() -> dict:
    return {k: v for k, v in db.session.execute(db.text("SELECT `key`, `value` FROM site_settings ORDER BY `key`"))}


def save_site_settings(values: dict):
    for key, value in values.items():
        db.session.execute(
            db.text("INSERT INTO site_settings (`key`, `value`) VALUES (:k, :v) "
                    "ON DUPLICATE KEY UPDATE `value` = VALUES(`value`)"),
            {"k": key[:60], "v": value},
        )
    db.session.commit()


def site_stats():
    return [dict(r) for r in db.session.execute(db.text("SELECT * FROM site_stats ORDER BY sort_order, id")).mappings()]


def save_site_stat(stat_id, values: dict):
    db.session.execute(db.text(
        "UPDATE site_stats SET label = :label, value_to = :value_to, suffix = :suffix, detail = :detail, "
        "is_pending = :is_pending, is_active = :is_active, sort_order = :sort_order WHERE id = :id"),
        {**values, "id": stat_id})
    db.session.commit()
