from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from sqlalchemy.exc import SQLAlchemyError

from ...calling import SETTINGS_ROLES, guard
from ...extensions import db
from ..forms import CONTENT_FLAGS, CONTENT_TEXT, SEO_KEYS, BusinessForm, ContentForm, ProfileForm, SeoForm
from .. import settings_store as store
from ...cms.branding import BRAND_KEYS

settings_bp = Blueprint("settings", __name__, url_prefix="/settings")
guard(settings_bp, SETTINGS_ROLES)

TABS = (("business", "Business & invoicing"), ("website", "Website contact"), ("seo", "SEO & sharing"),
        ("content", "Website content"), ("stats", "Homepage stats"))
TRUE = ("true", "1", "yes", "on")


def _lines(text):
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


def _pairs(text, keys):
    out = []
    for ln in _lines(text):
        left, _, right = ln.partition("|")
        out.append({keys[0]: left.strip(), keys[1]: right.strip()})
    return out


@settings_bp.route("/", methods=["GET", "POST"])
def index():
    tab = request.values.get("tab", "business")
    if tab not in dict(TABS):
        tab = "business"
    tables = store.website_tables()
    ctx = {"tab": tab, "tabs": TABS, "tables": tables}

    if tab == "business":
        form = BusinessForm(data=store.business() if request.method == "GET" else None)
        if request.method == "GET":
            form.default_gst_rate.data = Decimal(store.business()["default_gst_rate"] or 5)
            form.default_due_days.data = int(store.business()["default_due_days"] or 14)
        if form.validate_on_submit():
            values = {f.name: (str(f.data) if f.data is not None else "") for f in form if f.name not in ("csrf_token", "submit")}
            values["default_gst_rate"] = f"{form.default_gst_rate.data.normalize():f}"
            store.save_business(values)
            flash("Business details saved. New proformas use them straight away.", "success")
            return redirect(url_for("settings.index", tab=tab))
        ctx["form"] = form

    elif tab == "website":
        if not tables["company_profile"]:
            ctx["missing"] = "company_profile"
        else:
            profile = store.company_profile() or {}
            form = ProfileForm(data=profile if request.method == "GET" else None)
            if request.method == "GET" and profile:
                form.hours.data = "\n".join(f"{h.get('days', '')} | {h.get('time', '')}" for h in profile["hours_list"])
                form.handles.data = "\n".join(profile["handles_list"])
                form.socials.data = "\n".join(f"{s.get('label', '')} | {s.get('href', '')}" for s in profile["socials_list"])
            if form.validate_on_submit():
                socials = _pairs(form.socials.data, ("label", "href"))
                bad = [s["label"] for s in socials if not s["href"].startswith(("http://", "https://"))]
                if bad:
                    form.socials.errors.append(f"Each line needs “Label | https://link”. Check: {', '.join(bad)}.")
                else:
                    store.save_company_profile({f.name: f.data for f in form}, _pairs(form.hours.data, ("days", "time")),
                                               _lines(form.handles.data), socials)
                    flash("Website contact details saved — the website shows them on its next load.", "success")
                    return redirect(url_for("settings.index", tab=tab))
            ctx["form"] = form

    elif tab in ("seo", "content"):
        if not tables["site_settings"]:
            ctx["missing"] = "site_settings"
        else:
            current = store.site_settings()
            if tab == "seo":
                form = SeoForm(data={k: current.get(k, "") for k in SEO_KEYS} if request.method == "GET" else None)
            else:
                data = {k: current.get(k, "") for k in CONTENT_TEXT}
                data.update({k: (current.get(k) or "").lower() in TRUE for k in CONTENT_FLAGS})
                form = ContentForm(data=data if request.method == "GET" else None)
            if form.validate_on_submit():
                if tab == "seo":
                    values = {k: (form[k].data or "").strip() for k in SEO_KEYS}
                    if values["site_title_template"] and "%s" not in values["site_title_template"]:
                        form.site_title_template.errors.append("Must contain %s where the page name goes, e.g. “%s | BOSS”.")
                        values = None
                else:
                    values = {k: (form[k].data or "").strip() for k in CONTENT_TEXT}
                    values.update({k: "true" if form[k].data else "false" for k in CONTENT_FLAGS})
                if values is not None:
                    store.save_site_settings(values)
                    flash("Saved — the website picks this up on its next load.", "success")
                    return redirect(url_for("settings.index", tab=tab))
            known = set(SEO_KEYS) | set(CONTENT_FLAGS) | set(CONTENT_TEXT) | set(BRAND_KEYS)
            ctx["form"] = form
            ctx["other"] = {k: v for k, v in current.items() if k not in known} if tab == "content" else {}

    elif tab == "stats":
        if not tables["site_stats"]:
            ctx["missing"] = "site_stats"
        else:
            ctx["stats"] = store.site_stats()

    return render_template("sales/settings.html", **ctx)


@settings_bp.route("/stats/<int:stat_id>", methods=["POST"])
def save_stat(stat_id):
    f = request.form
    try:
        values = {"label": f.get("label", "").strip()[:120], "value_to": int(f.get("value_to") or 0),
                  "suffix": f.get("suffix", "").strip()[:10] or None, "detail": f.get("detail", "").strip()[:200] or None,
                  "is_pending": 1 if f.get("is_pending") else 0, "is_active": 1 if f.get("is_active") else 0,
                  "sort_order": int(f.get("sort_order") or 0)}
    except ValueError:
        flash("Value and order must be whole numbers.", "error")
        return redirect(url_for("settings.index", tab="stats"))
    if not values["label"]:
        flash("A stat needs a label.", "error")
        return redirect(url_for("settings.index", tab="stats"))
    try:
        store.save_site_stat(stat_id, values)
    except SQLAlchemyError:
        db.session.rollback()
        abort(400)
    flash(f"“{values['label']}” saved.", "success")
    return redirect(url_for("settings.index", tab="stats"))


@settings_bp.route("/site-key", methods=["POST"])
def save_site_key():
    """Edit one of the less common site_settings keys shown under Website content."""
    key = (request.form.get("key") or "").strip()
    if not key or key not in store.site_settings():
        abort(400)
    store.save_site_settings({key: request.form.get("value", "")})
    flash(f"“{key}” saved.", "success")
    return redirect(url_for("settings.index", tab="content"))
