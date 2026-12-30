"""Website logo and favicon.

Stored as `site_settings` rows (key/value, no schema change). The API sends
them out in /settings and the website uses them in the header, mobile menu,
footer and the browser tab. A blank value means "use the built-in artwork",
so clearing a field never leaves the site without a logo.
"""
import json

from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db
from .imagefile import ico_size, png_size, read_image, store_image
from .models import ChangeLog
from .views import MANAGE_ROLES, cms_bp

BRAND_KEYS = ("brand_logo_url", "brand_logo_dark_url", "brand_logo_wordmark", "brand_favicon_url")
SUBDIR = "brand"

LOGO_MAX = 2 * 1024 * 1024
FAVICON_MAX = 1024 * 1024
FAVICON_MIN_PX = 32

LOGO_TYPES = {"png", "jpg", "gif", "webp"}
FAVICON_TYPES = {"png", "ico"}


def _read(fs, kind: str):
    """Validate an upload. Returns (bytes, ext, mime) or raises ValueError."""
    if kind == "favicon":
        data, ext, mime = read_image(fs, max_bytes=FAVICON_MAX, allowed=FAVICON_TYPES)
        size = png_size(data) if ext == "png" else ico_size(data)
        if size:
            w, h = size
            if w != h:
                raise ValueError(f"A favicon must be square. That image is {w}×{h} px.")
            if w < FAVICON_MIN_PX:
                raise ValueError(f"That icon is {w}×{h} px. Use at least {FAVICON_MIN_PX}×{FAVICON_MIN_PX} (512×512 is best).")
        return data, ext, mime
    return read_image(fs, max_bytes=LOGO_MAX, allowed=LOGO_TYPES)


def _store(data: bytes, ext: str, mime: str) -> str:
    return store_image(data, ext, mime, SUBDIR)


def _current() -> dict:
    rows = db.session.execute(
        db.text("SELECT `key`, `value` FROM site_settings WHERE `key` IN :keys").bindparams(
            db.bindparam("keys", expanding=True)),
        {"keys": list(BRAND_KEYS)},
    )
    values = {k: v for k, v in rows}
    return {k: (values.get(k) or "") for k in BRAND_KEYS}


def _save(values: dict):
    for key, value in values.items():
        db.session.execute(
            db.text("INSERT INTO site_settings (`key`, `value`) VALUES (:k, :v) "
                    "ON DUPLICATE KEY UPDATE `value` = VALUES(`value`)"),
            {"k": key, "v": value},
        )


@cms_bp.route("/branding", methods=["GET", "POST"])
def branding():
    can_edit = current_user.role in MANAGE_ROLES
    current = _current()
    # No row yet means the default: the wordmark shows.
    current["brand_logo_wordmark"] = "false" if current["brand_logo_wordmark"].lower() == "false" else "true"
    errors = {}

    if request.method == "POST":
        if not can_edit:
            abort(403)
        new = dict(current)
        for field, key, kind in (("logo_file", "brand_logo_url", "logo"),
                                 ("logo_dark_file", "brand_logo_dark_url", "logo"),
                                 ("favicon_file", "brand_favicon_url", "favicon")):
            fs = request.files.get(field)
            if fs and fs.filename:
                try:
                    data, ext, mime = _read(fs, kind)
                except ValueError as exc:
                    errors[field] = str(exc)
                    continue
                new[key] = (data, ext, mime)  # stored below, once everything validates
            elif request.form.get("remove_" + field.removesuffix("_file")):
                new[key] = ""
        new["brand_logo_wordmark"] = "true" if request.form.get("show_wordmark") else "false"

        if not errors:
            # Old files are deliberately left in storage: the website caches
            # /settings for about a minute, and deleting the previous logo
            # straight away would show a broken image in that window.
            for key, value in new.items():
                if isinstance(value, tuple):
                    new[key] = _store(*value)
            changed = {k: [current[k] or None, new[k] or None] for k in BRAND_KEYS if (current[k] or "") != (new[k] or "")}
            if changed:
                _save({k: new[k] for k in changed})
                db.session.add(ChangeLog(user_id=current_user.id, user_name=current_user.name, resource="branding",
                                         record_key="logo-favicon", label="Logo & favicon", action="update",
                                         changes=json.loads(json.dumps(changed))))
                db.session.commit()
                flash("Logo & favicon saved — the website shows them within about a minute.", "success")
            else:
                flash("Nothing changed.", "info")
            return redirect(url_for("cms.branding"))
        flash("Not saved — check the highlighted file.", "error")

    site = current_app.config.get("WEBSITE_URL", "")
    return render_template(
        "cms/branding.html", b=current, errors=errors, can_edit=can_edit,
        show_wordmark=current["brand_logo_wordmark"] == "true",
        default_logo=f"{site}/brand/shield.png", default_favicon=f"{site}/favicon.ico",
    )
