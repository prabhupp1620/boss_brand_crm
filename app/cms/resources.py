"""What each website-content screen edits.

One generic set of views/templates serves every table; this module is where a
table's fields, list columns and grouping are described. Field types:

text, textarea, int, bool, select, icon, garment   plain columns
lines, links, garments, policy, panel              JSON columns, edited as text (see structured.py)
"""
from .models import (
    GARMENTS, ICONS, REVIEW_STATUSES, Capability, ContentBlock, Faq, Industry, NavItem, PageSection, Policy,
    ProcessStep, Project, Review, Solution,
)

# Website pages, in menu order: key → (label, path on the site).
PAGES = {
    "home": ("Home", "/"),
    "about": ("About", "/about"),
    "solutions": ("Solutions", "/solutions"),
    "industries": ("Industries", "/industries"),
    "customization": ("Customization", "/customization"),
    "ourwork": ("Our work", "/our-work"),
    "collections": ("Collections", "/collections"),
    "products": ("Products", "/products"),
    "reviews": ("Reviews", "/reviews"),
    "contact": ("Contact", "/contact"),
    "quote": ("Request a quote", "/quote"),
    "track": ("Track order", "/track"),
    "cart": ("Enquiry basket", "/cart"),
    "account": ("My account", "/account"),
}
PAGE_ALIASES = {"collection": "collections", "product": "products", "our-work": "ourwork"}

# Other screens that feed a page, shown on that page's content view.
PAGE_EXTRAS = {
    "home": [("capabilities", "Sourcing models"), ("process", "Process steps"), ("reviews", "Reviews"),
             ("@clients.index", "Client logos"), ("@hero_slides.index", "Banner film"),
             ("@settings.index", "Counters & site settings")],
    "about": [("process", "Process steps")],
    "solutions": [("solutions", "Solutions")],
    "industries": [("industries", "Industries")],
    "customization": [("@branding.index", "Branding methods")],
    "ourwork": [("projects", "Case studies")],
    "collections": [("@collections.index", "Collections")],
    "products": [("@products.index", "Products")],
    "reviews": [("reviews", "Reviews")],
    "contact": [("@contact_topics.index", "Contact topics"), ("@settings.index", "Contact details")],
}


# The order each page renders its sections in (from the website's page.tsx
# files). The site ignores page_sections.sort_order — layout lives in code — so
# the CRM lists sections in this order and doesn't offer to reorder them.
# Keys not listed here (added later) sort after these, FAQ heading last.
PAGE_LAYOUT = {
    "home": ["home.trust_pillars", "home.clients", "home.why_fail", "home.deserves_better", "home.collections",
             "home.products", "home.capabilities", "home.process", "home.order_cycle", "home.reviews", "home.cta",
             "home.faq"],
    "about": ["page.about.hero", "about.story", "about.vision", "about.mission", "about.faq", "about.cta"],
    "solutions": ["page.solutions.hero", "solutions.programme", "solutions.cta", "solutions.faq"],
    "industries": ["page.industries.hero", "industries.cta", "industries.faq"],
    "customization": ["page.customization.hero", "customization.studio", "customization.methods",
                      "customization.before_after", "customization.faq", "customization.cta"],
    "ourwork": ["page.ourwork.hero", "ourwork.process", "ourwork.cta", "ourwork.faq"],
    "collections": ["page.collections.hero", "collection.proof", "collection.others", "collections.faq"],
    "products": ["page.products.hero", "products.cta", "product.specification", "products.faq"],
    "reviews": ["page.reviews.hero", "reviews.form", "reviews.faq"],
    "contact": ["page.contact.hero", "contact.direct", "contact.faq"],
    "quote": ["page.quote.hero", "quote.promises", "quote.faq"],
    "track": ["page.track.hero", "track.help", "track.faq"],
    "cart": ["page.cart.hero"],
    "account": ["page.account.hero", "account.faq"],
}


# Placeholders the website fills in when it renders these sections.
SECTION_TOKENS = {
    "page.contact.hero": "{city} — the company's city",
    "page.products.hero": "{skus} — number of products, {collections} — number of collections",
    "page.collections.hero": "{skus} — number of products",
    "page.account.hero": "{email} — the signed-in buyer's email (used in Small print, the signed-in line)",
}


def hide_effect(key: str) -> str:
    if key.startswith("page.") or key.endswith(".faq") or key == "home.clients":
        return "Hiding this puts the website's original wording back; it doesn't remove the block."
    return "Hiding this removes the whole block from the page."


def layout_rank(key: str) -> tuple:
    order = PAGE_LAYOUT.get(page_of(key), [])
    if key in order:
        return (order.index(key), key)
    return (len(order) + (1 if key.endswith(".faq") else 0), key)


def page_of(key: str) -> str:
    parts = key.split(".")
    p = parts[1] if parts[0] == "page" and len(parts) > 1 else parts[0]
    return PAGE_ALIASES.get(p, p)


def page_choices():
    return [(k, v[0]) for k, v in PAGES.items()]


def F(name, label, type="text", required=False, max=None, hint=None, choices=None, full=None, default=None,
      min=None, readonly_on_edit=False):
    return dict(name=name, label=label, type=type, required=required, max=max, hint=hint, choices=choices,
                full=full if full is not None else type in ("textarea", "lines", "links", "policy", "panel", "garments"),
                default=default, min=min, readonly_on_edit=readonly_on_edit)


SORT = F("sort_order", "Order", "int", default=0, min=0, hint="Lowest shows first.")
ACTIVE = F("is_active", "Show on the website", "bool", default=True)
SLUG_HINT = "Lowercase words joined by hyphens. Used in links — changing it breaks old links."

RESOURCES = {
    "sections": dict(
        model=PageSection, label="Section heading", plural="Section headings", icon="layout",
        can_create=False, can_delete=False, can_move=False, title_field="title", order=("sort_order",),
        intro="Heading, standfirst and button of one block on a page.",
        fields=[
            F("eyebrow", "Eyebrow", max=120, hint="Small label above the heading."),
            F("title", "Heading", required=True, max=255),
            F("highlight", "Highlighted words", max=255, hint="Shown after the heading in the accent colour."),
            F("description", "Standfirst", "textarea", hint="The paragraph under the heading."),
            F("cta_label", "Button text", max=80),
            F("cta_href", "Button link", max=255, hint="A site path like /quote, or a full https:// link."),
            F("note", "Small print", max=255, full=True),
            ACTIVE,
        ],
        columns=[("key", "Key"), ("title", "Heading")],
    ),
    "blocks": dict(
        model=ContentBlock, label="Card", plural="Cards", icon="grid", group="section", title_field="title",
        order=("section", "sort_order", "id"),
        intro="The repeated cards under a section — pillars, reasons, steps, promises.",
        fields=[
            F("section", "Belongs to section", required=True, max=80, readonly_on_edit=True,
              hint="The section key, e.g. home.why_fail."),
            F("icon", "Icon", "icon", choices=ICONS),
            F("title", "Title", max=160),
            F("body", "Text", "textarea"),
            F("image_url", "Background image", "image", full=True,
              hint="Optional. Shown faded behind the text on the home page tiles (trust pillars, “Why most "
                   "corporate brands fail”, “Your brand deserves better”). Landscape works best — about "
                   "1200×600 px, JPG or WebP under 500 KB. Without one the tile shows its icon as a soft background."),
            SORT, ACTIVE,
        ],
        columns=[("section", "Section"), ("title", "Title"), ("body", "Text")],
    ),
    "faqs": dict(
        model=Faq, label="FAQ", plural="FAQs", icon="help", group="page", title_field="question",
        order=("page", "sort_order", "id"), intro="Questions and answers at the foot of each page.",
        fields=[
            F("page", "Page", "select", required=True, choices=page_choices),
            F("question", "Question", required=True, max=255, full=True),
            F("answer", "Answer", "textarea", required=True),
            SORT, ACTIVE,
        ],
        columns=[("page", "Page"), ("question", "Question")],
        unique=[("page", "question")],
    ),
    "capabilities": dict(
        model=Capability, label="Sourcing model", plural="Sourcing models", icon="layers", title_field="title",
        order=("sort_order", "id"), intro="Home page “One network…” cards and comparison table.",
        fields=[
            F("title", "Title", required=True, max=120),
            F("slug", "Slug", required=True, max=60, hint=SLUG_HINT),
            F("description", "Description", "textarea", required=True),
            F("highlights", "Highlights", "lines", hint="One per line."),
            F("compare_moq", "Compare: MOQ", required=True, max=60),
            F("compare_lead_time", "Compare: lead time", required=True, max=60),
            F("compare_risk", "Compare: risk", required=True, max=120),
            F("compare_best_for", "Compare: best for", required=True, max=120),
            SORT, ACTIVE,
        ],
        columns=[("title", "Title"), ("compare_moq", "MOQ"), ("compare_lead_time", "Lead time")],
        unique=[("slug",)],
    ),
    "process": dict(
        model=ProcessStep, label="Process step", plural="Process steps", icon="repeat", title_field="title",
        order=("sort_order", "id"), intro="The “Brief on Monday…” timeline.",
        fields=[
            F("code", "Code", required=True, max=10, hint="Short label like 01."),
            F("title", "Title", required=True, max=120),
            F("description", "Description", "textarea", required=True),
            F("duration", "Duration", required=True, max=60, hint="e.g. Day 1–2"),
            F("start_day", "Starts on day", "int", required=True, min=0),
            F("end_day", "Ends on day", "int", required=True, min=0),
            F("output", "What you get", required=True, max=200, full=True),
            SORT, ACTIVE,
        ],
        columns=[("code", "Code"), ("title", "Title"), ("duration", "Duration")],
        unique=[("code",)],
    ),
    "industries": dict(
        model=Industry, label="Industry", plural="Industries", icon="building", title_field="name",
        order=("sort_order", "id"), intro="Cards on /industries.",
        fields=[
            F("name", "Name", required=True, max=120),
            F("slug", "Slug", required=True, max=60, hint=SLUG_HINT),
            F("description", "Description", "textarea", required=True),
            F("garment", "Illustration", "garment", required=True, choices=GARMENTS),
            F("needs", "Typical needs", "links", hint="One per line: Label | /link"),
            SORT, ACTIVE,
        ],
        columns=[("name", "Name"), ("garment", "Illustration")],
        unique=[("slug",)],
    ),
    "solutions": dict(
        model=Solution, label="Solution", plural="Solutions", icon="target", title_field="name",
        order=("sort_order", "id"), intro="Programmes on /solutions.",
        fields=[
            F("name", "Name", required=True, max=120),
            F("slug", "Slug", required=True, max=60, hint=SLUG_HINT + " Also the #anchor on /solutions."),
            F("outcome", "Outcome line", required=True, max=255, full=True),
            F("description", "Description", "textarea", required=True),
            F("includes", "What's included", "lines", hint="One per line."),
            F("best_for", "Best for", "lines", hint="One sector per line."),
            F("draws", "Draws from collections", "links", hint="One per line: Label | /link"),
            F("garments", "Illustrations", "garments", choices=GARMENTS),
            F("cta_label", "Button text", required=True, max=80),
            F("cta_href", "Button link", required=True, max=255),
            SORT, ACTIVE,
        ],
        columns=[("name", "Name"), ("outcome", "Outcome")],
        unique=[("slug",)],
    ),
    "projects": dict(
        model=Project, label="Case study", plural="Case studies", icon="briefcase", title_field="client",
        order=("sort_order", "id"), intro="Projects on /our-work.",
        fields=[
            F("client", "Client", required=True, max=160),
            F("code", "Code", required=True, max=20, hint="Unique short reference, e.g. BB-0142."),
            F("sector", "Sector", required=True, max=60),
            F("garment", "Illustration", "garment", required=True, choices=GARMENTS),
            F("requirement", "The brief", "textarea", required=True),
            F("products", "Products", required=True, max=255),
            F("quantity", "Quantity", required=True, max=80),
            F("customization", "Customization", required=True, max=160),
            F("result", "Result", "textarea", required=True),
            SORT, ACTIVE,
        ],
        columns=[("client", "Client"), ("sector", "Sector"), ("quantity", "Quantity")],
        unique=[("code",)],
    ),
    "policies": dict(
        model=Policy, label="Policy", plural="Policies", icon="file-text", title_field="title",
        order=("sort_order", "id"), intro="Privacy, terms, shipping and refund pages under /policies.",
        fields=[
            F("title", "Title", required=True, max=160),
            F("slug", "Slug", required=True, max=80, hint=SLUG_HINT + " The page is /policies/<slug>."),
            F("summary", "Summary", "textarea", required=True),
            F("sections", "Content", "policy", required=True,
              hint="“## Heading” starts a section. Plain lines are paragraphs, “- ” lines a bullet list, "
                   "“> ” lines a highlighted note. Add {#anchor} after a heading to keep its link fixed."),
            F("disclaimer", "Disclaimer", "lines", hint="One paragraph per line. Leave empty for none."),
            F("updated_label", "“Last updated” text", max=60, hint="e.g. 25 December 2026"),
            F("is_draft", "Mark as draft (shows a draft notice)", "bool", default=True),
            SORT, ACTIVE,
        ],
        columns=[("title", "Title"), ("slug", "Slug"), ("updated_label", "Updated")],
        unique=[("slug",)],
    ),
    "nav": dict(
        model=NavItem, label="Menu item", plural="Menus", icon="menu", group="menu", title_field="label",
        order=("menu", "sort_order", "id"), intro="Top navigation and footer columns.",
        fields=[
            F("menu", "Menu", "select", required=True, choices=[("primary", "Top navigation"), ("footer", "Footer")]),
            F("label", "Label", required=True, max=80),
            F("href", "Link", max=255, hint="Leave empty for a footer column heading."),
            F("panel", "Drop-down / column links", "panel",
              hint="“## Column heading”, then one link per line: Label | /link | optional description."),
            F("pending", "Coming soon (shown but not clickable)", "bool", default=False),
            SORT, ACTIVE,
        ],
        columns=[("menu", "Menu"), ("label", "Label"), ("href", "Link")],
    ),
    "reviews": dict(
        model=Review, label="Review", plural="Reviews", icon="star", group="status", title_field="name",
        order=("status", "sort_order", "id"), can_create=False, intro="Buyer reviews sent from the website.",
        fields=[
            F("status", "Status", "select", required=True, choices=[(s, s.title()) for s in REVIEW_STATUSES]),
            F("rating", "Rating (1–5)", "int", required=True, min=1, max=5),
            F("name", "Name", required=True, max=160),
            F("company", "Company", max=200),
            F("city", "City", required=True, max=120),
            F("product_label", "Product", required=True, max=200),
            F("body", "Review", "textarea", required=True),
            F("status_note", "Moderation note (internal)", max=255, full=True),
            F("is_verified", "Verified buyer", "bool", default=False),
            SORT,
        ],
        columns=[("name", "Name"), ("company", "Company"), ("rating", "Rating"), ("body", "Review")],
    ),
}
