"""Doocti posts call status / CDR events here. No login: a shared token authenticates it."""
import hmac

from flask import Blueprint, abort, jsonify, request

from ...extensions import csrf
from ..provider import settings
from ..services import handle_webhook

webhook_bp = Blueprint("calling_webhook", __name__, url_prefix="/calling/webhook")


@webhook_bp.route("/doocti", methods=["GET", "POST"])
@csrf.exempt
def doocti():
    expected = settings()["webhook_token"]
    given = request.args.get("token") or request.headers.get("X-Webhook-Token") or ""
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        abort(403)

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = request.form.to_dict() or request.args.to_dict()
    payload.pop("token", None)
    if not payload:
        return jsonify(ok=False, error="empty payload"), 400

    call, event = handle_webhook(payload)
    return jsonify(ok=True, matched=bool(call), call=call.id if call else None, event=event.id)
