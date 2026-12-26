"""Banner carousel film slides.

The website's hero carousel leads with a video slide. It used to be six
`site_settings` rows that only a developer could sensibly edit; this is the
same thing as records, so marketing can swap the film without a deploy.

The API reads `hero_video_slides` first and falls back to the old settings
keys when no active row exists, so deactivating every slide restores the
previously configured banner rather than emptying it.
"""

import re

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import login_required

from ..extensions import db
from ..forms import HeroVideoSlideForm
from ..models import HeroVideoSlide
from ..storage import get_storage
from ..uploads import (
    MAX_VIDEO_BYTES,
    delete_upload,
    save_image,
    save_video,
    start_video_upload,
    upload_exists,
)

hero_slides_bp = Blueprint("hero_slides", __name__, url_prefix="/hero-slides")

PER_PAGE = 20
UPLOAD_SUBDIR = "hero"


def _apply_form(slide: HeroVideoSlide, form: HeroVideoSlideForm) -> None:
    """Copy the form onto the row, resolving both media fields.

    An upload wins over a typed path: if someone picked a file *and* left an
    old URL in the text box, the file is what they just did.
    """
    slide.title = form.title.data.strip()
    slide.blurb = (form.blurb.data or "").strip() or None
    slide.label = (form.label.data or "").strip() or None
    slide.href = (form.href.data or "").strip() or None
    slide.sort_order = form.sort_order.data or 0
    slide.is_active = form.is_active.data

    # --- video
    if form.video_file.data:
        previous = slide.video_url
        slide.video_url = save_video(form.video_file.data, UPLOAD_SUBDIR)
        # Only bin the old file once the new one is safely stored, and never
        # a path that was typed in by hand - delete_upload ignores anything
        # the active backend does not recognise as its own.
        if previous and previous != slide.video_url:
            delete_upload(previous)
    elif form.video_url.data is not None:
        # Also where a direct-to-bucket upload lands: the page's script fills
        # this field with the stored path once the browser has sent the file.
        typed = (form.video_url.data or "").strip()
        if typed and typed != slide.video_url:
            if typed.startswith("/uploads/") and not upload_exists(typed):
                raise ValueError("The uploaded video was not found. Upload it again.")
            previous = slide.video_url
            slide.video_url = typed
            if previous:
                delete_upload(previous)

    # --- poster
    if form.poster_file.data:
        previous = slide.poster_url
        slide.poster_url = save_image(form.poster_file.data, UPLOAD_SUBDIR)
        if previous and previous != slide.poster_url:
            delete_upload(previous)
    elif form.remove_poster.data:
        if slide.poster_url:
            delete_upload(slide.poster_url)
        slide.poster_url = None
    else:
        typed = (form.poster_url.data or "").strip()
        slide.poster_url = typed or None


def _has_video(slide: HeroVideoSlide | None, form: HeroVideoSlideForm) -> bool:
    """A slide must end up with a film, from an upload, a path, or already."""
    if form.video_file.data:
        return True
    if (form.video_url.data or "").strip():
        return True
    return bool(slide and slide.video_url)


@hero_slides_bp.route("/")
@login_required
def index():
    page = request.args.get("page", 1, type=int)
    pagination = db.paginate(
        db.select(HeroVideoSlide).order_by(
            HeroVideoSlide.sort_order.asc(), HeroVideoSlide.id.asc()
        ),
        page=page, per_page=PER_PAGE, error_out=False,
    )
    return render_template(
        "hero_slides/index.html", pagination=pagination, slides=pagination.items
    )


@hero_slides_bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    form = HeroVideoSlideForm()
    if form.validate_on_submit():
        if not _has_video(None, form):
            form.video_file.errors.append("Upload a video or give a path to one.")
        else:
            slide = HeroVideoSlide()
            try:
                _apply_form(slide, form)
            except ValueError as exc:
                form.video_file.errors.append(str(exc))
            else:
                db.session.add(slide)
                db.session.commit()
                flash(f"Slide “{slide.title}” created.", "success")
                return redirect(url_for("hero_slides.index"))

    return render_template("hero_slides/form.html", form=form, slide=None)


@hero_slides_bp.route("/<int:slide_id>/edit", methods=["GET", "POST"])
@login_required
def edit(slide_id):
    slide = db.session.get(HeroVideoSlide, slide_id) or abort(404)
    form = HeroVideoSlideForm(obj=slide)

    if form.validate_on_submit():
        if not _has_video(slide, form):
            form.video_file.errors.append("Upload a video or give a path to one.")
        else:
            try:
                _apply_form(slide, form)
            except ValueError as exc:
                form.video_file.errors.append(str(exc))
            else:
                db.session.commit()
                flash(f"Slide “{slide.title}” updated.", "success")
                return redirect(url_for("hero_slides.index"))

    return render_template("hero_slides/form.html", form=form, slide=slide)


@hero_slides_bp.route("/video-upload", methods=["POST"])
@login_required
def video_upload():
    """Start a direct upload of a banner film; the browser then sends the file
    to the returned `upload_url` and puts `path` into the form's video field."""
    data = request.get_json(silent=True) or {}
    origin = request.headers.get("Origin") or request.host_url.rstrip("/")
    try:
        info = start_video_upload(
            str(data.get("filename") or ""), int(data.get("size") or 0), origin, UPLOAD_SUBDIR
        )
    except (TypeError, ValueError) as exc:
        return jsonify(error=str(exc)), 400
    if info["upload_url"] is None:  # local disk: send it back to us
        info["upload_url"] = url_for(".local_video_put", filename=info["path"].rsplit("/", 1)[-1])
        info["local"] = True
    return jsonify(info)


@hero_slides_bp.route("/video-upload/<filename>", methods=["PUT"])
@login_required
def local_video_put(filename):
    """Receiving end of a direct upload when files live on local disk."""
    storage = get_storage()
    if not hasattr(storage, "write_stream") or not re.fullmatch(r"[0-9a-f]{32}\.(mp4|webm)", filename):
        abort(404)
    # The app-wide 8 MB cap is for forms; a film gets the video ceiling.
    request.max_content_length = MAX_VIDEO_BYTES
    storage.write_stream(UPLOAD_SUBDIR, filename, request.stream)
    return jsonify(ok=True)


@hero_slides_bp.route("/<int:slide_id>/toggle", methods=["POST"])
@login_required
def toggle(slide_id):
    slide = db.session.get(HeroVideoSlide, slide_id) or abort(404)
    slide.is_active = not slide.is_active
    db.session.commit()
    flash(
        f"“{slide.title}” {'activated' if slide.is_active else 'deactivated'}.",
        "success",
    )
    return redirect(request.referrer or url_for("hero_slides.index"))


@hero_slides_bp.route("/<int:slide_id>/delete", methods=["POST"])
@login_required
def delete(slide_id):
    slide = db.session.get(HeroVideoSlide, slide_id) or abort(404)
    title = slide.title
    # The uploaded files go with the row. Nothing else references them -
    # each slide owns its own media - and leaving them behind would quietly
    # fill the bucket with films no page can reach.
    for url in (slide.video_url, slide.poster_url):
        if url:
            delete_upload(url)
    db.session.delete(slide)
    db.session.commit()
    flash(f"Slide “{title}” deleted.", "success")
    return redirect(url_for("hero_slides.index"))
