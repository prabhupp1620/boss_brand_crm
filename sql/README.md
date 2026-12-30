# Database change log

Every schema or data change that has to be applied to the production database
(Cloud SQL `bossbrand`, reached only from inside the VPC, so it runs through
the `boss-brand-crm-init` Cloud Run job). Apply in this order. Every step is
idempotent and safe to re-run. None of them alters or drops an existing table.

| # | Change | File | How it runs in prod | Status |
|---|--------|------|---------------------|--------|
| 1 | HR tables + leave types | (SQLAlchemy) | job: `flask --app run.py hr-init` | ✅ applied 2026-12-16 |
| 2 | Calling + sales tables (`call_*`, `crm_*`) | (SQLAlchemy) | job: `flask --app run.py crm-init` | ✅ applied 2026-12-16 |
| 3 | `hero_video_slides` table + backfill | `boss_brand_apis/boss_brand_api/scripts/sql/2026_11_hero_video_slides.sql` | job, SQL piped in | ✅ applied 2026-12-16 |
| 4 | ERP: 12 `inv_*` / `pur_*` tables | `sql/2026_12_01_erp_inventory_purchasing.sql` | job: `flask --app run.py erp-init` (also adds a MAIN warehouse) | ✅ applied 2026-12-26 |
| 5 | Website content change log: `cms_change_log` | `sql/2026_12_02_cms_change_log.sql` | job: `flask --app run.py cms-init` | ✅ applied 2026-12-26 |
| 6 | 27 new `page_sections` rows (page headers, FAQ headings, a few in-page headings), so the CRM can edit them | `boss_brand_apis/boss_brand_api/scripts/sql/2026_12_cms_page_sections.sql` | job, SQL piped in | ✅ applied 2026-12-26 |
| 7 | Clear the seeded "SAMPLE REEL" placeholder thumbnail from banner films that are no longer the sample film | `sql/2026_12_03_clear_sample_thumbnail.sql` | job, SQL piped in | ✅ applied 2026-12-26 |
| 8 | Logo & favicon: 4 `site_settings` keys (`brand_logo_url`, `brand_logo_dark_url`, `brand_logo_wordmark`, `brand_favicon_url`) | none — key/value rows, written by the CRM on first save | nothing to run | ✅ no DB change needed |
| 9 | Tile background images: `content_blocks.image_url` (nullable VARCHAR 512) | `boss_brand_apis/boss_brand_api/scripts/sql/2026_12_04_content_block_image.sql` | job, SQL piped in — **before** deploying the API/CRM that read it | ✅ applied 2026-12-30 |
| 10 | Customer designs from /customization: new `quote_designs` table (mockups, logo files, layout; linked to the quote on submit) | `boss_brand_apis/boss_brand_api/scripts/sql/2026_12_05_quote_designs.sql` | job, SQL piped in — **before** deploying the API with `/designs` | ✅ applied 2026-12-30 |

Notes
- Steps 4–5: the `.sql` files are the exact DDL the init commands create, kept
  so the schema change can be reviewed. Use either; don't hand-edit one without
  the other.
- Step 6 inserts rows only and never overwrites a row edited in the CRM
  (`ON DUPLICATE KEY UPDATE key = key`). The website falls back to its built-in
  wording until it runs, so the order relative to the website deploy doesn't matter.
- Step 7 is data only: it sets `poster_url` to NULL where it still equals
  `/media/showreel-sample.jpg`, so the website shows the film's first frame until a
  thumbnail is set in the CRM. The settings fallback keeps the placeholder while it
  still points at the sample film.
- Step 9 adds one nullable column, guarded by an information_schema check so it
  re-runs safely on MySQL 8. Run it before the new API and CRM go live: both
  select the column, and a missing column would break the home page cards.
- Step 10 creates one new table and alters nothing. Designs uploaded but never
  sent with a quote keep `quote_request_id` NULL and can be cleared after a few weeks.
- Demo data commands (`hr-demo`, `calls-demo`, `crm-demo`, `erp-demo`) are for
  local databases only. Never run them in the job.
- After applying, mark the row ✅ with the date.
