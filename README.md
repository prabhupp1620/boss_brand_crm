# Boss Brand CRM — Admin Panel

Flask admin panel for the Boss Brand B2B website. Authentication, user management
and a dashboard shell, backed by the local MySQL `boss_brand` database.

## Run it

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt

./venv/bin/python -m flask --app run.py seed   # creates tables + bootstrap admin
./venv/bin/python run.py                       # http://127.0.0.1:5000
```

**Test login** (from `.env`, shown on the login page until real onboarding exists):

| Email | Password |
| --- | --- |
| `admin@bossbrand.ai` | `Admin@123` |

## Layout

```
run.py                     app entry point
app/
  __init__.py              application factory
  config.py                env-driven config (reads .env)
  extensions.py            db, login manager, csrf, migrate
  models.py                User model -> `users` table
  forms.py                 WTForms (login, user, profile, password)
  cli.py                   `flask init-db`, `flask seed`
  blueprints/
    auth.py                /login, /logout
    dashboard.py           /
    users.py               /users  (list, create, edit, enable/disable, delete)
    profile.py             /profile (details + password change)
  templates/               Jinja templates (layout.html is the admin shell)
  static/css/app.css       design system — tokens, components, dark mode
  static/js/app.js         theme toggle, mobile nav, flash, confirms
```

## Database

Connection comes from `.env` (`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`)
and is assembled into a `mysql+pymysql://` URI in `app/config.py`.

`users` table:

| Column | Type | Notes |
| --- | --- | --- |
| id | int PK | auto increment |
| name | varchar(120) | |
| email | varchar(190) | unique, indexed |
| password_hash | varchar(255) | werkzeug PBKDF2 hash |
| phone | varchar(30) | nullable |
| role | varchar(30) | `admin` \| `manager` \| `staff` |
| is_active | bool | inactive users cannot sign in |
| last_login_at | datetime | stamped on each successful login |
| created_at / updated_at | datetime | |

Schema changes after this point should go through Flask-Migrate:

```bash
./venv/bin/python -m flask --app run.py db init      # once
./venv/bin/python -m flask --app run.py db migrate -m "add leads"
./venv/bin/python -m flask --app run.py db upgrade
```

## HR module

Employees, departments, attendance, leave and payroll live in `app/hr/`
(models, forms, calculations in `services.py`, one blueprint per screen in
`views/`) with templates in `templates/hr/`. All tables are prefixed `hr_`.

```bash
./venv/bin/python -m flask --app run.py hr-init   # creates hr_* tables + default leave types
```

Run `hr-init` once per database (local and production) — it only creates
missing tables, so it is safe to re-run.

```bash
./venv/bin/python -m flask --app run.py hr-demo            # sample company to try things out
./venv/bin/python -m flask --app run.py hr-demo --remove   # delete it again (only rows tagged [demo])
```

Never run `hr-demo` against production.

| Menu | What it does |
| --- | --- |
| HR overview | Headcount, who's out, pending approvals, holidays, birthdays |
| Employees | Profiles, job, reporting line, bank/statutory details, exit |
| Departments / Designations | Org structure and job titles |
| Attendance | Daily register (bulk mark) and a monthly grid report |
| Leave requests | Record, approve, reject, cancel; balance + overlap checks |
| Leave balances | Per-employee per-year quota, with overrides |
| Leave types / Holidays | Quotas, paid vs unpaid, holiday calendar |
| Salary structures | Monthly earnings/deductions with revision history |
| Payroll & payslips | Monthly run: draft → processed → paid, printable payslips, bank CSV |

**Access:** HR menus need role `admin` or `manager`; salary, payroll and full
bank/PAN details need `admin` (`HR_ROLES` / `PAYROLL_ROLES` in `app/hr/__init__.py`).

**Rules worth knowing:**
- Leave days count working days only. Weekly off defaults to Sunday; set
  `HR_WEEKLY_OFF_DAYS=5,6` in `.env` for Saturday + Sunday. Optional holidays
  still count as working days.
- Leave can't cross a year boundary (balances are per calendar year).
- Payroll pays full monthly rates and deducts loss of pay =
  fixed earnings × unpaid days ÷ days in month. Unpaid days are: days before
  joining / after exit, approved unpaid leave, and attendance marked absent
  (half-day = 0.5).
- Regenerating a draft payroll rebuilds every payslip and drops manual edits.
- Employees with payslips can't be deleted — set them to Exited.

## Calling module (Doocti)

RMs claim website enquiries, click-to-call customers through Doocti (RM's phone
rings first, then the customer), and log every call with its recording,
outcome and follow-up. Code lives in `app/calling/`, templates in
`templates/calling/`, tables are prefixed `call_`.

```bash
./venv/bin/python -m flask --app run.py calls-init            # create call_* tables + import leads/enquiries
./venv/bin/python -m flask --app run.py calls-demo            # sample RMs, customers and calls (local only)
./venv/bin/python -m flask --app run.py calls-demo --remove   # delete the sample data again
```

It runs in **simulator** mode until `CALL_PROVIDER=doocti` and the `DOOCTI_*`
settings are in `.env`. **Setup, Doocti configuration, caller ID numbers and the
RM process:** [docs/DOOCTI_SETUP.md](docs/DOOCTI_SETUP.md).

| Menu | What it does |
| --- | --- |
| My call queue | Who to call next: overdue callbacks, new enquiries, retries. "Call next" |
| Claim customers | Unclaimed enquiries (number masked); claim, or managers assign |
| Customers | Profile: quotes/orders, enquiries, call history + recordings, follow-ups, Call button |
| Follow-ups | Overdue / today / upcoming callbacks; done, snooze, cancel |
| Call log | Every call with filters, recordings, CSV export |
| Calling dashboard | Claims, attempts, connect rate, talk time, follow-ups, per-RM table |
| Numbers & agents | Caller IDs, which users can call, webhook URL and log (admin) |

## Companies, orders, analytics, settings

Code in `app/sales/`, templates in `templates/sales/`, tables prefixed `crm_`.

```bash
./venv/bin/python -m flask --app run.py crm-init            # create crm_* (and call_*) tables, build companies from customers
./venv/bin/python -m flask --app run.py crm-demo            # sample companies/orders/payments (local only; run calls-demo first)
./venv/bin/python -m flask --app run.py crm-demo --remove   # delete them again
```

| Menu | What it does |
| --- | --- |
| Analytics (admin, manager) | Lead → order funnel, booked vs collected by month, lead sources, top products/companies, RM performance |
| Sales → Companies | One record per client business; contacts, quotes, orders, revenue, balance due. Built automatically from the company names on leads/enquiries (“Acme Pvt Ltd” = “ACME”) |
| Sales → Orders | Create from a website quote (“Create order” on a customer or company) or by hand; lines with per-line GST, discount, shipping; status confirmed → in production → ready → dispatched → delivered; payments and balance; courier/AWB; printable proforma / order confirmation (CGST+SGST for same-state, IGST otherwise); CSV export |
| Administration → Settings (admin) | Business & invoicing details for proformas; **and the live website's** contact details (`company_profile`), SEO/sharing text and content flags (`site_settings`) and homepage counters (`site_stats`) |

Rules: only managers can cancel an order (with a reason) or delete payments; orders with
payments can't be deleted; deleting an order puts its quote back to “quoted”. Orders link to
`quote_requests` / `products` without DB foreign keys because those website tables use
unsigned ids.

## Inventory & purchasing (ERP)

Code in `app/erp/`, templates in `templates/erp/`, tables prefixed `inv_` (stock) and
`pur_` (purchasing). Visible to admin, manager and staff.

```bash
./venv/bin/python -m flask --app run.py erp-init            # create inv_* / pur_* tables (plus call_/crm_), add a MAIN warehouse
./venv/bin/python -m flask --app run.py erp-demo            # sample warehouses, items, suppliers, POs, receipts, bills (local only; run crm-demo first for reservations)
./venv/bin/python -m flask --app run.py erp-demo --remove   # delete them again (everything tagged "[demo]")
```

| Menu | What it does |
| --- | --- |
| Inventory → Overview | Stock value, low-stock list, open POs, payables due/overdue, recent stock movements |
| Inventory → Items | Blanks, fabric, trims, packaging, finished goods; SKU, colour/size, HSN, GST, reorder level/qty, usual supplier, optional link to a website product; opening stock on create; adjust (add / remove / physical count) and transfer between warehouses; CSV export |
| Inventory → Stock | Item × warehouse balances (on hand, reserved, available, value); full stock ledger with filters and CSV; active reservations |
| Inventory → Warehouses | Store locations, one default |
| Purchasing → Suppliers | GSTIN/PAN, payment terms, bank details; POs, bills and balance owed |
| Purchasing → Purchase orders | Draft → sent → part received → received (or closed / cancelled); stock or service lines with per-line GST, freight; prefill from an item, a supplier's low stock, or a sales order; printable PO (CGST+SGST vs IGST by supplier state) |
| Purchasing → Goods receipts | GRN against a sent PO: accepted qty goes into stock at the PO price, rejected qty is recorded but not counted |
| Purchasing → Bills | From a GRN or by hand; due date from supplier terms; payments; due / overdue / paid with ageing |
| Sales → Order → Materials | Reserve stock for an order, issue it to production, release it; "Purchase for this order" |

How stock moves: every change goes through `erp.services.post_move`, which locks the
`inv_stock` row, writes an `inv_moves` ledger line and keeps a moving-average cost (updated on
receipts and opening stock). Stock can't go negative, and can't drop below what is reserved
for orders. Marking an order **dispatched** issues its reservations, **cancelled** releases them, and deleting an
order releases them first.

Rules: adjustments, warehouses, sending/closing/cancelling POs, bills, bill payments and
deletes are manager-only (staff can view, create items/POs, receive goods, transfer and
reserve). Up to 10% over the ordered quantity can be received. A PO with receipts can be
closed but not cancelled or deleted; items and suppliers with history can only be
deactivated. Each GRN can be billed once and a supplier's bill numbers must be unique.

## Website content

Code in `app/cms/`, templates in `templates/cms/`. Edits the public website's own
tables (`page_sections`, `content_blocks`, `faqs`, `capabilities`, `process_steps`,
`industries`, `solutions`, `projects`, `policies`, `nav_items`, `reviews`), which the
API owns. The CRM adds only `cms_change_log`.

```bash
./venv/bin/python -m flask --app run.py cms-init   # create cms_change_log
```

| Menu | What it does |
| --- | --- |
| Website content → Pages & sections | Each page's headings, standfirsts, buttons and cards, listed in the order the page shows them, plus that page's FAQs |
| FAQs, Sourcing models, Process steps, Industries, Solutions, Case studies, Policies, Menus | The repeating lists on the site. JSON columns are edited as plain text: one item per line, `Label \| /link`, or `## Heading` blocks for policies and menu columns |
| Reviews | Publish / reject / mark spam reviews sent from the website |
| Logo & favicon | Website logo (plus an optional version for dark backgrounds), whether the BOSSBRAND name shows beside it, and the browser-tab favicon. Blank = the built-in shield and icon. Admins and managers only |
| Change history | Every edit with who, when and the before/after of each field. Deletes keep the full last version |

How it behaves:
- The site picks up changes within about a minute (60-second API cache; the first visit after that refreshes it).
- Section order on a page is fixed in the website code, so sections can't be reordered. Cards, FAQs and list items can.
- Hiding a page header or FAQ heading brings back the site's built-in wording. Hiding any other section removes that block from the page.
- Anyone with CRM access can edit. Only admins and managers can delete; everyone else should hide.

Database changes to apply in production are listed in [sql/README.md](sql/README.md).

## Notes

- CSRF protection is on for every POST (Flask-WTF).
- Passwords are hashed; the plaintext test password only lives in `.env`.
- Before deploying: set a real `SECRET_KEY`, remove the credentials hint block in
  `templates/auth/login.html`, and run behind gunicorn/uwsgi instead of `run.py`.
