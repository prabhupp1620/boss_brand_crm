"""Telephony provider: Doocti click-to-call + webhook parsing, and a local simulator.

Doocti does not publish its API, so the request and the webhook field names are
read from .env (see docs/DOOCTI_SETUP.md). The defaults below cover the common
field names cloud-telephony vendors use; adjust once Doocti sends the API sheet.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime

from .phone import dial_format


def _env(name, default=""):
    return (os.getenv(name) or default).strip()


def _env_json(name, default):
    raw = _env(name)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def settings() -> dict:
    return {
        "provider": _env("CALL_PROVIDER", "simulator").lower(),
        "c2c_url": _env("DOOCTI_C2C_URL"),
        "method": _env("DOOCTI_C2C_METHOD", "POST").upper(),
        "body_format": _env("DOOCTI_C2C_BODY_FORMAT", "json").lower(),  # json | form | query
        "params": _env_json("DOOCTI_C2C_PARAMS", {
            "agent_number": "{agent}", "customer_number": "{customer}",
            "caller_id": "{cli}", "reference": "{ref}",
        }),
        "token": _env("DOOCTI_API_TOKEN"),
        "auth_header": _env("DOOCTI_AUTH_HEADER", "Authorization"),
        "auth_prefix": os.getenv("DOOCTI_AUTH_PREFIX", "Bearer "),
        "call_id_field": _env("DOOCTI_CALL_ID_FIELD", "call_id"),
        "number_format": _env("DOOCTI_NUMBER_FORMAT", "10"),
        "timeout": float(_env("DOOCTI_TIMEOUT", "10") or 10),
        "webhook_token": _env("DOOCTI_WEBHOOK_TOKEN"),
        "webhook_fields": _env_json("DOOCTI_WEBHOOK_FIELDS", {}),
        "status_map": _env_json("DOOCTI_STATUS_MAP", {}),
        "recording_proxy": _env("DOOCTI_RECORDING_PROXY", "true").lower() in ("1", "true", "yes"),
        "max_attempts": int(_env("CALL_MAX_ATTEMPTS", "3") or 3),
        "retry_gap_minutes": int(_env("CALL_RETRY_GAP_MINUTES", "120") or 120),
    }


def is_simulator() -> bool:
    return settings()["provider"] != "doocti"


def is_configured() -> bool:
    s = settings()
    return s["provider"] == "doocti" and bool(s["c2c_url"])


@dataclass
class DialResult:
    ok: bool
    provider: str
    provider_call_id: str | None = None
    error: str | None = None
    raw: str = ""


def _dig(data, path):
    """Read 'data.call_id' style paths out of nested JSON."""
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def click_to_call(*, ref, agent_number, customer_number, cli_number, agent_id="", campaign="") -> DialResult:
    """Ask the provider to ring the RM (leg A) and then bridge the customer (leg B)."""
    s = settings()
    if s["provider"] != "doocti":
        return DialResult(ok=True, provider="simulator", provider_call_id="sim-" + ref)
    if not s["c2c_url"]:
        return DialResult(ok=False, provider="doocti", error="DOOCTI_C2C_URL is not set in .env.")

    fmt = s["number_format"]
    values = {
        "{agent}": dial_format(agent_number, fmt), "{customer}": dial_format(customer_number, fmt),
        "{cli}": dial_format(cli_number, fmt) if cli_number else "", "{ref}": ref,
        "{agent_id}": agent_id or "", "{campaign}": campaign or "", "{token}": s["token"],
    }

    def fill(value):
        if isinstance(value, str):
            for k, v in values.items():
                value = value.replace(k, v)
        return value

    params = {k: fill(v) for k, v in s["params"].items()}
    url = fill(s["c2c_url"])
    headers = {"Accept": "application/json", "User-Agent": "BossBrandCRM/1.0"}
    if s["token"] and s["auth_header"]:
        headers[s["auth_header"]] = f"{s['auth_prefix']}{s['token']}"

    data = None
    if s["method"] == "GET" or s["body_format"] == "query":
        sep = "&" if "?" in url else "?"
        url = url + sep + urllib.parse.urlencode(params)
    elif s["body_format"] == "form":
        data = urllib.parse.urlencode(params).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    else:
        data = json.dumps(params).encode()
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=s["method"])
    try:
        with urllib.request.urlopen(req, timeout=s["timeout"]) as resp:
            body = resp.read(65536).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = e.read(4096).decode("utf-8", "replace")
        return DialResult(ok=False, provider="doocti", error=f"Doocti returned HTTP {e.code}: {body[:160]}", raw=body)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return DialResult(ok=False, provider="doocti", error=f"Could not reach Doocti: {e}")

    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        status = str(payload.get("status", "")).lower()
        if payload.get("success") is False or payload.get("error") or status in ("error", "failed", "fail", "false"):
            msg = payload.get("message") or payload.get("error") or payload.get("msg") or body[:160]
            return DialResult(ok=False, provider="doocti", error=f"Doocti refused the call: {msg}", raw=body)
        call_id = _dig(payload, s["call_id_field"])
    else:
        call_id = None
    return DialResult(ok=True, provider="doocti", provider_call_id=str(call_id) if call_id else None, raw=body)


# --------------------------------------------------------------------------- webhooks

DEFAULT_FIELDS = {
    "ref": ["reference", "ref", "crm_ref", "custom", "custom_field", "uui", "unique_ref", "extra"],
    "call_id": ["call_id", "callid", "uniqueid", "unique_id", "call_uuid", "calluuid", "uuid", "id"],
    "status": ["status", "call_status", "disposition", "dialstatus", "dial_status", "event"],
    "agent_status": ["agent_status", "agent_dialstatus", "agent_disposition", "leg_a_status"],
    "direction": ["direction", "call_type", "calltype", "type"],
    "agent_number": ["agent_number", "agent", "agent_phone", "agentnumber", "from"],
    "customer_number": ["customer_number", "customer", "destination", "customer_phone", "caller", "caller_number", "to"],
    "cli": ["caller_id", "cli", "did", "virtual_number", "did_number"],
    "start": ["start_time", "starttime", "call_start", "start", "created_at"],
    "answer": ["answer_time", "answertime", "answered_at", "connect_time"],
    "end": ["end_time", "endtime", "call_end", "end", "hangup_time"],
    "duration": ["duration", "total_duration", "call_duration", "totalduration"],
    "talk": ["talk_time", "talktime", "billsec", "bill_sec", "talk_duration", "conversation_duration", "answered_duration"],
    "recording": ["recording_url", "recordingurl", "recording", "record_url", "recording_file", "recordingfile"],
    "hangup": ["hangup_cause", "hangupcause", "hangup_reason", "reason", "cause"],
}

STATUS_WORDS = {
    "completed": ["answered", "answer", "completed", "complete", "connected", "success", "successful"],
    "no-answer": ["no answer", "noanswer", "not answered", "unanswered", "missed", "no response", "customer no answer"],
    "busy": ["busy", "user busy", "customer busy"],
    "failed": ["failed", "failure", "congestion", "chanunavail", "unavailable", "invalid", "error", "switched off", "not reachable"],
    "cancelled": ["cancel", "cancelled", "canceled", "abandoned", "hangup before answer"],
    "agent-missed": ["agent no answer", "agent missed", "agent not answered", "agent busy", "agent unavailable"],
    "ringing": ["ringing", "initiated", "queued", "dialing", "dialling", "originate", "originated", "agent ringing", "customer ringing"],
    "in-progress": ["in progress", "inprogress", "bridged", "oncall", "on call", "live", "agent answered", "customer answered"],
}


def _clean(word) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(word or "").lower()).strip()


def normalize_status(raw, agent_raw=None) -> str | None:
    custom = {(_clean(k)): v for k, v in settings()["status_map"].items()}
    for value, is_agent in ((agent_raw, True), (raw, False)):
        word = _clean(value)
        if not word:
            continue
        if word in custom:
            return custom[word]
        for status, words in STATUS_WORDS.items():
            if word in (_clean(w) for w in words):
                # An agent leg that wasn't answered means the RM missed it.
                if is_agent and status in ("no-answer", "busy", "failed", "cancelled"):
                    return "agent-missed"
                if is_agent and status in ("completed", "in-progress", "ringing"):
                    break  # agent answered: the customer leg decides
                return status
    return None


def _first(payload, names):
    lower = {str(k).lower(): v for k, v in payload.items()}
    for name in names:
        v = lower.get(name.lower())
        if v not in (None, ""):
            return v
    return None


def _to_int(value):
    if value in (None, ""):
        return None
    try:
        text = str(value).strip()
        if ":" in text:  # 00:01:35
            parts = [int(float(p)) for p in text.split(":")]
            total = 0
            for p in parts:
                total = total * 60 + p
            return total
        return int(float(text))
    except ValueError:
        return None


def _to_dt(value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) or str(value).isdigit():
        n = float(value)
        if n > 1e12:
            n /= 1000
        return datetime.fromtimestamp(n)
    text = str(value).strip().replace("T", " ").split("+")[0].rstrip("Z")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


@dataclass
class CallUpdate:
    ref: str | None = None
    call_id: str | None = None
    status: str | None = None
    raw_status: str | None = None
    direction: str | None = None
    agent_number: str | None = None
    customer_number: str | None = None
    cli: str | None = None
    started_at: datetime | None = None
    answered_at: datetime | None = None
    ended_at: datetime | None = None
    duration: int | None = None
    talk: int | None = None
    recording_url: str | None = None
    hangup_cause: str | None = None
    payload: dict = field(default_factory=dict)


def flatten(payload) -> dict:
    """Merge one level of nesting ({"data": {...}}) so field lookups find nested keys."""
    flat = {}
    for k, v in (payload or {}).items():
        if isinstance(v, dict):
            for k2, v2 in v.items():
                flat.setdefault(k2, v2)
        else:
            flat[k] = v
    return flat


def parse_webhook(payload: dict) -> CallUpdate:
    fields = {**DEFAULT_FIELDS, **{k: (v if isinstance(v, list) else [v]) for k, v in settings()["webhook_fields"].items()}}
    flat = flatten(payload)
    get = lambda key: _first(flat, fields[key])  # noqa: E731

    raw_status, agent_raw = get("status"), get("agent_status")
    duration, talk = _to_int(get("duration")), _to_int(get("talk"))
    status = normalize_status(raw_status, agent_raw)
    if status is None and talk:
        status = "completed"
    direction = _clean(get("direction"))
    if direction:
        direction = "inbound" if direction.startswith(("in", "incoming")) else "outbound"

    return CallUpdate(
        ref=str(get("ref")) if get("ref") else None,
        call_id=str(get("call_id")) if get("call_id") else None,
        status=status, raw_status=str(raw_status)[:60] if raw_status else None,
        direction=direction or None,
        agent_number=str(get("agent_number") or "") or None,
        customer_number=str(get("customer_number") or "") or None,
        cli=str(get("cli") or "") or None,
        started_at=_to_dt(get("start")), answered_at=_to_dt(get("answer")), ended_at=_to_dt(get("end")),
        duration=duration, talk=talk,
        recording_url=str(get("recording")) if get("recording") else None,
        hangup_cause=str(get("hangup"))[:120] if get("hangup") else None,
        payload=payload,
    )


def recording_headers() -> dict:
    s = settings()
    if s["token"] and s["auth_header"]:
        return {s["auth_header"]: f"{s['auth_prefix']}{s['token']}"}
    return {}
