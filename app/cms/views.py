"""Website content screens — one set of generic views for every content table.

Edits go straight into the website's tables; the site picks them up within its
60-second API cache. Every change is written to `cms_change_log`.
"""
from datetime import date, datetime
from decimal import Decimal

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db, login_manager
from . import structured as st
from .imagefile import read_image, store_image
from .models import ChangeLog, ContentBlock, Faq, PageSection, Review
from .resources import PAGE_EXTRAS, PAGES, RESOURCES, SECTION_TOKENS, hide_effect, layout_rank, page_of

cms_bp = Blueprint("cms", __name__, url_prefix="/website")
MANAGE_ROLES = ("admin", "manager")

# "image" fields (tile backgrounds). Request bodies stop at 8 MB app-wide.
IMAGE_MAX = 3 * 1024 * 1024
IMAGE_TYPES = {"png", "jpg", "webp"}
IMAGE_SUBDIR = "content"


@cms_bp.before_request
def _signed_in():
    if not current_user.is_authenticated:
        return login_manager.unauthorized()


def can_delete():
    return current_user.role in MANAGE_ROLES


# --------------------------------------------------------------------------- helpers

def _spec(res):
    spec = RESOURCES.get(res)
    if not spec:
        abort(404)
    return spec


def _get(res, rid):
    spec = _spec(res)
    if res != "sections":
        try:
            rid = int(rid)
        except (TypeError, ValueError):
            abort(404)
    return db.session.get(spec["model"], rid) or abort(404)


def _choices(field):
    ch = field["choices"]
    ch = ch() if callable(ch) else ch
    return [c if isinstance(c, tuple) else (c, c) for c in (ch or [])]


def _back(default):
    nxt = request.values.get("next") or ""
    return nxt if nxt.startswith("/") and not nxt.startswith("//") else default


def _jsonable(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def snapshot(spec, row):
    snap = {f["name"]: _jsonable(getattr(row, f["name"])) for f in spec["fields"]}
    if "key" in row.__table__.c:
        snap["key"] = row.key
    return snap


def row_label(spec, row):
    return str(getattr(row, spec["title_field"], None) or getattr(row, "key", None) or f"#{row.id}")[:255]


def log(res, row, action, changes=None):
    spec = RESOURCES[res]
    db.session.add(ChangeLog(user_id=current_user.id, user_name=current_user.name, resource=res,
                             record_key=str(row.id), label=row_label(spec, row), action=action, changes=changes))


def _store_uploads(values):
    """Write checked uploads (see parse_form) to storage; swap in their paths."""
    for k, v in list(values.items()):
        if isinstance(v, tuple) and v and v[0] == "__upload__":
            values[k] = store_image(v[1], v[2], v[3], IMAGE_SUBDIR)


def form_values(spec, row):
    """Row → what the inputs show."""
    out = {}
    for f in spec["fields"]:
        v = getattr(row, f["name"]) if row is not None else f["default"]
        t = f["type"]
        if t == "lines":
            out[f["name"]] = st.lines_to_text(v)
        elif t == "links":
            out[f["name"]] = st.links_to_text(v)
        elif t == "policy":
            out[f["name"]] = st.policy_to_text(v)
        elif t == "panel":
            out[f["name"]] = {"text": st.panel_to_text(v), "feature": (v or {}).get("feature") or {}}
        elif t == "garments":
            out[f["name"]] = list(v or [])
        elif t == "bool":
            out[f["name"]] = bool(v)
        else:
            out[f["name"]] = "" if v is None else str(v)
    return out


def parse_form(spec, editing):
    """request.form → (clean values, errors, raw values to re-show)."""
    values, errors, raw = {}, {}, {}
    cols = spec["model"].__table__.c
    for f in spec["fields"]:
        name, t = f["name"], f["type"]
        if editing and f["readonly_on_edit"]:
            continue
        nullable = cols[name].nullable
        try:
            if t == "image":
                # Upload wins, then "remove", else the stored value is left as
                # it is. A new file is only checked here; it is written to
                # storage by _store_uploads once the whole form is valid, so a
                # typo elsewhere doesn't leave orphan files in the bucket.
                fs = request.files.get(name)
                if fs and fs.filename:
                    values[name] = ("__upload__",) + read_image(fs, max_bytes=IMAGE_MAX, allowed=IMAGE_TYPES)
                elif request.form.get(name + "__remove"):
                    values[name] = None
                elif not editing:
                    values[name] = None
            elif t == "bool":
                raw[name] = values[name] = name in request.form
            elif t == "garments":
                picked = request.form.getlist(name)
                raw[name] = picked
                allowed = [c[0] for c in _choices(f)]
                values[name] = [g for g in picked if g in allowed]
            elif t == "panel":
                feat_raw = {k: request.form.get(f"{name}__{k}", "") for k in st.FEATURE_KEYS}
                text = request.form.get(name, "")
                raw[name] = {"text": text, "feature": feat_raw}
                values[name] = st.parse_panel(text, st.parse_feature(feat_raw))
            else:
                text = request.form.get(name, "")
                raw[name] = text
                if t == "lines":
                    v = st.parse_lines(text)
                    if f["required"] and not v:
                        raise ValueError("Add at least one line.")
                    values[name] = v if v or not nullable else None
                elif t == "links":
                    v = st.parse_links(text)
                    if f["required"] and not v:
                        raise ValueError("Add at least one link.")
                    values[name] = v
                elif t == "policy":
                    values[name] = st.parse_policy(text)
                elif t == "int":
                    text = text.strip()
                    if not text:
                        if f["required"]:
                            raise ValueError("Required.")
                        values[name] = f["default"] or 0
                    else:
                        try:
                            n = int(text)
                        except ValueError:
                            raise ValueError("Enter a whole number.")
                        if f["min"] is not None and n < f["min"]:
                            raise ValueError(f"Must be at least {f['min']}.")
                        if f["max"] is not None and n > f["max"]:
                            raise ValueError(f"Must be at most {f['max']}.")
                        values[name] = n
                elif t in ("select", "garment", "icon"):
                    v = text.strip()
                    allowed = [c[0] for c in _choices(f)]
                    if not v:
                        if f["required"]:
                            raise ValueError("Pick one.")
                        values[name] = None
                    elif v not in allowed:
                        raise ValueError("Pick one of the options.")
                    else:
                        values[name] = v
                else:  # text / textarea
                    v = text.strip()
                    if f["required"] and not v:
                        raise ValueError("Required.")
                    if f["max"] and len(v) > f["max"]:
                        raise ValueError(f"Keep it under {f['max']} characters (now {len(v)}).")
                    values[name] = v or (None if nullable else "")
        except ValueError as exc:
            errors[name] = str(exc)
    return values, errors, raw


def _unique_errors(spec, values, row):
    errors = {}
    model = spec["model"]
    for cols in spec.get("unique", []):
        if any(c not in values for c in cols):
            continue
        q = db.select(model).filter_by(**{c: values[c] for c in cols})
        if row is not None:
            q = q.where(model.id != row.id)
        if db.session.scalar(q.limit(1)):
            errors[cols[-1]] = "Another entry already uses this." if len(cols) == 1 else \
                "This question is already on that page."
    return errors


def _group_rows(res, row):
    """The rows `row` is reordered among."""
    spec = RESOURCES[res]
    model = spec["model"]
    if res == "sections":
        rows = [s for s in db.session.scalars(db.select(PageSection)) if page_of(s.key) == page_of(row.key)
                and not s.key.startswith("page.")]
    elif spec.get("group"):
        rows = db.session.scalars(db.select(model).filter_by(**{spec["group"]: getattr(row, spec["group"])})).all()
    else:
        rows = db.session.scalars(db.select(model)).all()
    return sorted(rows, key=lambda r: (r.sort_order or 0, str(r.id)))


def _ordered(res, q):
    spec = RESOURCES[res]
    model = spec["model"]
    return q.order_by(*[getattr(model, c) for c in spec["order"]])


def section_name(key):
    last = key.split(".")[-1]
    return {"hero": "Page header", "faq": "FAQ heading", "cta": "Call-to-action band"}.get(
        last, last.replace("_", " ").capitalize())


# --------------------------------------------------------------------------- overview & pages

@cms_bp.route("/")
def index():
    sections = db.session.scalars(db.select(PageSection)).all()
    blocks = db.session.execute(db.select(ContentBlock.section, db.func.count(ContentBlock.id))
                                .group_by(ContentBlock.section)).all()
    faqs = db.session.execute(db.select(Faq.page, db.func.count(Faq.id)).group_by(Faq.page)).all()
    stats = {k: {"sections": 0, "cards": 0, "faqs": 0, "hidden": 0} for k in PAGES}
    for s in sections:
        p = stats.setdefault(page_of(s.key), {"sections": 0, "cards": 0, "faqs": 0, "hidden": 0})
        p["sections"] += 1
        p["hidden"] += 0 if s.is_active else 1
    for sec, n in blocks:
        stats.setdefault(page_of(sec), {"sections": 0, "cards": 0, "faqs": 0, "hidden": 0})["cards"] += n
    for page, n in faqs:
        stats.setdefault(page, {"sections": 0, "cards": 0, "faqs": 0, "hidden": 0})["faqs"] += n
    counts = {res: db.session.scalar(db.select(db.func.count()).select_from(spec["model"]))
              for res, spec in RESOURCES.items() if res not in ("sections", "blocks", "faqs")}
    pending = db.session.scalar(db.select(db.func.count(Review.id)).filter_by(status="pending"))
    recent = db.session.scalars(db.select(ChangeLog).order_by(ChangeLog.at.desc()).limit(8)).all()
    return render_template("cms/index.html", pages=PAGES, stats=stats, counts=counts, pending=pending,
                           recent=recent, resources=RESOURCES)


@cms_bp.route("/pages/<page>")
def page(page):
    if page not in PAGES:
        abort(404)
    rows = [s for s in db.session.scalars(db.select(PageSection)) if page_of(s.key) == page]
    rows.sort(key=lambda s: layout_rank(s.key))
    all_blocks = db.session.scalars(db.select(ContentBlock).order_by(ContentBlock.sort_order, ContentBlock.id)).all()
    by_section = {}
    for b in all_blocks:
        if page_of(b.section) == page:
            by_section.setdefault(b.section, []).append(b)
    keys = {s.key for s in rows}
    entries = sorted([(layout_rank(r.key), "section", r) for r in rows] +
                     [(layout_rank(k), "group", k) for k in by_section if k not in keys], key=lambda e: e[0])
    entries = [(kind, obj) for _, kind, obj in entries]
    faqs = db.session.scalars(db.select(Faq).filter_by(page=page).order_by(Faq.sort_order, Faq.id)).all()
    extras = []
    for target, label in PAGE_EXTRAS.get(page, []):
        extras.append((label, url_for(target[1:]) if target.startswith("@") else url_for("cms.listing", res=target)))
    return render_template("cms/page.html", page=page, page_label=PAGES[page][0], path=PAGES[page][1],
                           entries=entries, by_section=by_section, faqs=faqs, extras=extras,
                           section_name=section_name, can_delete=can_delete(), hide_effect=hide_effect)


# --------------------------------------------------------------------------- generic CRUD

@cms_bp.route("/<res>/")
def listing(res):
    spec = _spec(res)
    model = spec["model"]
    q = db.select(model)
    group, term = request.args.get("g", ""), request.args.get("q", "").strip()
    if spec.get("group") and group:
        q = q.filter_by(**{spec["group"]: group})
    if term:
        like = f"%{term}%"
        text_cols = [getattr(model, f["name"]) for f in spec["fields"] if f["type"] in ("text", "textarea")]
        q = q.where(db.or_(*[c.like(like) for c in text_cols]))
    rows = db.session.scalars(_ordered(res, q)).all()
    if res == "sections":
        rows.sort(key=lambda r: (list(PAGES).index(page_of(r.key)) if page_of(r.key) in PAGES else 99,
                                 layout_rank(r.key)))
        if group:
            rows = [r for r in rows if page_of(r.key) == group]
    groups = []
    if spec.get("group"):
        gcol = getattr(model, spec["group"])
        groups = [g for (g,) in db.session.execute(db.select(gcol).distinct().order_by(gcol))]
    return render_template("cms/list.html", res=res, spec=spec, rows=rows, groups=groups, group=group, term=term,
                           can_delete=can_delete(), pages=PAGES)


def _render_form(res, spec, row, values, errors):
    return render_template("cms/form.html", res=res, spec=spec, row=row, values=values, errors=errors,
                           choices=_choices, back=_back(url_for("cms.listing", res=res)), can_delete=can_delete(),
                           section_name=section_name, history=_history_for(res, row) if row is not None else [],
                           tokens=SECTION_TOKENS.get(row.key) if res == "sections" and row is not None else None,
                           hide_note=hide_effect(row.key) if res == "sections" and row is not None else None)


def _history_for(res, row):
    return db.session.scalars(db.select(ChangeLog).filter_by(resource=res, record_key=str(row.id))
                              .order_by(ChangeLog.at.desc()).limit(10)).all()


@cms_bp.route("/<res>/new", methods=["GET", "POST"])
def create(res):
    spec = _spec(res)
    if not spec.get("can_create", True):
        abort(404)
    if request.method == "POST":
        values, errors, raw = parse_form(spec, editing=False)
        errors.update({k: v for k, v in _unique_errors(spec, values, None).items() if k not in errors})
        if not errors:
            _store_uploads(values)
            row = spec["model"](**values)
            db.session.add(row)
            db.session.flush()
            log(res, row, "create", snapshot(spec, row))
            db.session.commit()
            flash(f"{spec['label']} “{row_label(spec, row)}” added. The website shows it within a minute.", "success")
            return redirect(_back(url_for("cms.listing", res=res)))
        flash("Fix the highlighted fields.", "error")
        return _render_form(res, spec, None, raw, errors)
    values = form_values(spec, None)
    if spec.get("group"):  # prefill the group, and put the new row last in it
        g = request.args.get(spec["group"])
        if g:
            values[spec["group"]] = g
            model = spec["model"]
            last = db.session.scalar(db.select(db.func.max(model.sort_order))
                                     .where(getattr(model, spec["group"]) == g))
            values["sort_order"] = str((last or 0) + 10)
    return _render_form(res, spec, None, values, {})


@cms_bp.route("/<res>/<rid>/edit", methods=["GET", "POST"])
def edit(res, rid):
    spec = _spec(res)
    row = _get(res, rid)
    if request.method == "POST":
        values, errors, raw = parse_form(spec, editing=True)
        errors.update({k: v for k, v in _unique_errors(spec, values, row).items() if k not in errors})
        if not errors:
            _store_uploads(values)
            before = snapshot(spec, row)
            if res == "reviews" and values.get("status") == "published" and not row.published_at:
                row.published_at = datetime.now()
            for f in spec["fields"]:  # same set in another order is not an edit
                n = f["name"]
                if f["type"] == "garments" and n in values and set(values[n]) == set(getattr(row, n) or []):
                    values[n] = getattr(row, n)
            for k, v in values.items():
                setattr(row, k, v)
            after = snapshot(spec, row)
            changes = {k: [before[k], after[k]] for k in after if before.get(k) != after[k]}
            if changes:
                log(res, row, "update", changes)
                db.session.commit()
                flash(f"Saved “{row_label(spec, row)}”. The website shows it within a minute.", "success")
            else:
                flash("Nothing changed.", "info")
            return redirect(_back(url_for("cms.listing", res=res)))
        flash("Fix the highlighted fields.", "error")
        raw.update({f["name"]: form_values(spec, row)[f["name"]] for f in spec["fields"]
                    if f["readonly_on_edit"] or f["type"] == "image"})
        return _render_form(res, spec, row, raw, errors)
    return _render_form(res, spec, row, form_values(spec, row), {})


@cms_bp.route("/<res>/<rid>/toggle", methods=["POST"])
def toggle(res, rid):
    spec = _spec(res)
    row = _get(res, rid)
    if not hasattr(row, "is_active"):
        abort(404)
    row.is_active = not row.is_active
    log(res, row, "show" if row.is_active else "hide")
    db.session.commit()
    flash(f"“{row_label(spec, row)}” is now {'shown on' if row.is_active else 'hidden from'} the website.", "success")
    return redirect(_back(url_for("cms.listing", res=res)))


@cms_bp.route("/<res>/<rid>/move/<direction>", methods=["POST"])
def move(res, rid, direction):
    spec = _spec(res)
    if spec.get("can_move") is False:
        abort(404)
    row = _get(res, rid)
    rows = _group_rows(res, row)
    if direction not in ("up", "down") or row not in rows:
        abort(400)
    i = rows.index(row)
    j = i - 1 if direction == "up" else i + 1
    if 0 <= j < len(rows):
        for n, r in enumerate(rows):  # renumber so ties can't make a swap a no-op
            r.sort_order = (n + 1) * 10
        rows[i].sort_order, rows[j].sort_order = rows[j].sort_order, rows[i].sort_order
        log(res, row, "move", {"direction": direction})
        db.session.commit()
    return redirect(_back(url_for("cms.listing", res=res)))


@cms_bp.route("/<res>/<rid>/delete", methods=["POST"])
def delete(res, rid):
    spec = _spec(res)
    if not spec.get("can_delete", True):
        abort(404)
    row = _get(res, rid)
    if not can_delete():
        flash("Only a manager can delete website content. Hide it instead.", "error")
        return redirect(_back(url_for("cms.listing", res=res)))
    label = row_label(spec, row)
    log(res, row, "delete", snapshot(spec, row))
    db.session.delete(row)
    db.session.commit()
    flash(f"Deleted “{label}”. Its last version is kept in the change history.", "success")
    return redirect(_back(url_for("cms.listing", res=res)))


@cms_bp.route("/reviews/<int:rid>/status/<status>", methods=["POST"])
def review_status(rid, status):
    row = _get("reviews", rid)
    if status not in ("published", "rejected", "spam", "pending"):
        abort(400)
    before = row.status
    row.status = status
    if status == "published" and not row.published_at:
        row.published_at = datetime.now()
    log("reviews", row, "status", {"status": [before, status]})
    db.session.commit()
    flash(f"Review from {row.name} marked {status}.", "success")
    return redirect(_back(url_for("cms.listing", res="reviews")))


# --------------------------------------------------------------------------- history

@cms_bp.route("/history")
def history():
    q = db.select(ChangeLog)
    res, key = request.args.get("res", ""), request.args.get("key", "")
    if res:
        q = q.filter_by(resource=res)
    if key:
        q = q.filter_by(record_key=key)
    page_no = request.args.get("page", 1, type=int)
    pagination = db.paginate(q.order_by(ChangeLog.at.desc()), page=page_no, per_page=40, error_out=False)
    return render_template("cms/history.html", pagination=pagination, entries=pagination.items, res=res, key=key,
                           resources=RESOURCES)


@cms_bp.route("/history/<int:hid>")
def history_entry(hid):
    entry = db.session.get(ChangeLog, hid) or abort(404)
    spec = RESOURCES.get(entry.resource, {})
    labels = {f["name"]: f["label"] for f in spec.get("fields", [])}
    exists = False
    if spec:
        try:
            exists = _get(entry.resource, entry.record_key) is not None
        except Exception:  # noqa: BLE001 — a deleted row 404s
            exists = False
    return render_template("cms/history_entry.html", e=entry, spec=spec, labels=labels, exists=exists)


@cms_bp.app_context_processor
def _cms_context():
    if not current_user.is_authenticated:
        return {}
    try:
        n = db.session.scalar(db.select(db.func.count(Review.id)).filter_by(status="pending"))
    except Exception:  # noqa: BLE001 — never break every page over a badge
        db.session.rollback()
        n = 0
    return {"cms_pending_reviews": n or 0, "website_url": current_app.config.get("WEBSITE_URL", "")}
