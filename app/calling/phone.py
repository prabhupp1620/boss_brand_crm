"""Indian phone number helpers: matching key, display, masking, dialling format."""
import re


def digits(raw) -> str:
    return re.sub(r"\D", "", raw or "")


def phone_key(raw) -> str | None:
    """Last 10 digits of a mobile/landline — the same person whatever prefix they typed."""
    d = digits(raw)
    if len(d) < 8:
        return None
    return d[-10:]


def normalize(raw) -> str | None:
    """Store numbers as +91XXXXXXXXXX (10-digit Indian) or +<digits> for anything else."""
    d = digits(raw)
    if len(d) < 8:
        return None
    if len(d) == 10:
        return "+91" + d
    if len(d) == 11 and d.startswith("0"):
        return "+91" + d[1:]
    if len(d) == 12 and d.startswith("91"):
        return "+" + d
    return "+" + d


def display_number(raw) -> str:
    n = normalize(raw)
    if not n:
        return raw or ""
    if n.startswith("+91") and len(n) == 13:
        return f"+91 {n[3:8]} {n[8:]}"
    return n


def mask_number(raw) -> str:
    n = normalize(raw)
    if not n:
        return ""
    return f"{n[:-10]} {n[-10:-8]}XXX XX{n[-3:]}" if len(n) >= 13 else n[:-4] + "XXXX"


def dial_format(raw, style="10") -> str:
    """Format for the telephony API: '10' -> 98xxxxxxxx, '0' -> 098..., '91' -> 9198..., '+91' -> +9198..."""
    n = normalize(raw) or ""
    if not n.startswith("+91"):
        return n.lstrip("+") if style in ("10", "0", "91") else n
    local = n[3:]
    return {"10": local, "0": "0" + local, "91": "91" + local}.get(style, n)
