-- Website content: change log of CRM edits (cms_change_log)
-- Date: 2026-12-25 · Owner: CRM (boss_brand_crm)
-- Same result as `flask --app run.py cms-init` (which is what the deploy runs); this file is the
-- reviewable record of the schema it creates.
-- Idempotent: CREATE TABLE IF NOT EXISTS, safe to re-run. MySQL 8 / MariaDB.
-- Creates new tables only; no existing table is altered.

SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS cms_change_log (
	id INTEGER NOT NULL AUTO_INCREMENT,
	at DATETIME NOT NULL,
	user_id INTEGER,
	user_name VARCHAR(120),
	resource VARCHAR(30) NOT NULL,
	record_key VARCHAR(80) NOT NULL,
	label VARCHAR(255),
	action VARCHAR(12) NOT NULL,
	changes JSON,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL,
	KEY `ix_cms_change_log_at` (`at`),
	KEY `ix_cms_change_log_record` (`resource`, `record_key`),
	KEY `ix_cms_change_log_resource` (`resource`),
	KEY `ix_cms_change_log_user_id` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
