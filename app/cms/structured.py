"""Plain-text editing for the website's JSON columns.

Marketing shouldn't have to write JSON, so each structured column gets a small
line-based format that converts losslessly both ways:

lines     one item per line                       ["a", "b"]
links     Label | /href                           [{"label", "href"}]
policy    ## Heading {#anchor}                    [{"id", "heading", "body", "list", "note"}]
          paragraph (one per line)
          - list item
          > note
panel     ## Column heading                       {"columns": [{"heading", "links": [{label, href, description?}]}]}
          Label | /href | optional description

`parse_*` raise ValueError with a line number so the form can say what's wrong.
"""
import re


def _clean(text):
    return [ln.rstrip() for ln in (text or "").replace("\r\n", "\n").split("\n")]


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:60] or "section"


# --------------------------------------------------------------------------- lines

def lines_to_text(value):
    return "\n".join(str(v) for v in (value or []))


def parse_lines(text):
    return [ln.strip() for ln in _clean(text) if ln.strip()]


# --------------------------------------------------------------------------- links

def _link_to_line(link, with_description=False):
    parts = [link.get("label", ""), link.get("href", "")]
    if with_description and link.get("description"):
        parts.append(link["description"])
    return " | ".join(parts)


def links_to_text(value):
    return "\n".join(_link_to_line(l) for l in (value or []))


def _parse_link(line, n, allow_description=False):
    parts = [p.strip() for p in line.split("|")]
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise ValueError(f"Line {n}: write it as “Label | /link”.")
    if len(parts) > (3 if allow_description else 2):
        raise ValueError(f"Line {n}: too many “|” separators.")
    link = {"label": parts[0], "href": parts[1]}
    if allow_description and len(parts) == 3 and parts[2]:
        link["description"] = parts[2]
    return link


def parse_links(text):
    return [_parse_link(ln.strip(), n) for n, ln in enumerate(_clean(text), 1) if ln.strip()]


# --------------------------------------------------------------------------- policy sections

def policy_to_text(sections):
    out = []
    for s in sections or []:
        head = f"## {s.get('heading', '')}"
        if s.get("id") and s["id"] != slugify(s.get("heading", "")):
            head += f" {{#{s['id']}}}"
        out.append(head)
        out += [str(p) for p in s.get("body") or []]
        out += [f"- {i}" for i in s.get("list") or []]
        out += [f"> {i}" for i in s.get("note") or []]
        out.append("")
    return "\n".join(out).rstrip("\n")


_HEAD = re.compile(r"^##\s+(.*?)(?:\s+\{#([a-z0-9-]+)\})?\s*$")


def parse_policy(text):
    sections, cur = [], None
    for n, raw in enumerate(_clean(text), 1):
        ln = raw.strip()
        if not ln:
            continue
        m = _HEAD.match(ln)
        if m:
            heading = m.group(1).strip()
            if not heading:
                raise ValueError(f"Line {n}: the heading after “##” is empty.")
            cur = {"id": m.group(2) or slugify(heading), "heading": heading, "body": []}
            sections.append(cur)
            continue
        if cur is None:
            raise ValueError(f"Line {n}: start with a “## Heading” line.")
        if ln.startswith("- "):
            cur.setdefault("list", []).append(ln[2:].strip())
        elif ln.startswith("> "):
            cur.setdefault("note", []).append(ln[2:].strip())
        else:
            cur["body"].append(ln)
    if not sections:
        raise ValueError("Add at least one “## Heading” section.")
    ids = [s["id"] for s in sections]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"Two sections share the anchor “{sorted(dupes)[0]}” — rename one heading or add {{#anchor}}.")
    return sections


# --------------------------------------------------------------------------- nav panel

def panel_to_text(panel):
    if not panel:
        return ""
    out = []
    for col in panel.get("columns") or []:
        out.append(f"## {col.get('heading', '')}")
        out += [_link_to_line(l, with_description=True) for l in col.get("links") or []]
        out.append("")
    return "\n".join(out).rstrip("\n")


FEATURE_KEYS = ("title", "body", "href", "cta")


def parse_feature(values):
    """values: {title, body, href, cta} from four form inputs. All empty → None."""
    feat = {k: (values.get(k) or "").strip() for k in FEATURE_KEYS}
    if not any(feat.values()):
        return None
    if not feat["title"] or not feat["href"]:
        raise ValueError("The feature card needs at least a title and a link.")
    return feat


def parse_panel(text, feature=None):
    columns, cur = [], None
    for n, raw in enumerate(_clean(text), 1):
        ln = raw.strip()
        if not ln:
            continue
        if ln.startswith("## "):
            cur = {"heading": ln[3:].strip(), "links": []}
            columns.append(cur)
            continue
        if cur is None:
            raise ValueError(f"Line {n}: start with a “## Column heading” line.")
        cur["links"].append(_parse_link(ln, n, allow_description=True))
    if not columns and not feature:
        return None
    panel = {"columns": columns}
    if feature:
        panel["feature"] = feature
    return panel
