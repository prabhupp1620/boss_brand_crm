-- ERP: inventory (inv_*) and purchasing (pur_*) tables
-- Date: 2026-12-25 · Owner: CRM (boss_brand_crm)
-- Same result as `flask --app run.py erp-init` (which is what the deploy runs); this file is the
-- reviewable record of the schema it creates.
-- Idempotent: CREATE TABLE IF NOT EXISTS, safe to re-run. MySQL 8 / MariaDB.
-- Creates new tables only; no existing table is altered.

SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS inv_warehouses (
	id INTEGER NOT NULL AUTO_INCREMENT,
	code VARCHAR(12) NOT NULL,
	name VARCHAR(120) NOT NULL,
	address TEXT,
	is_default BOOL NOT NULL,
	is_active BOOL NOT NULL,
	notes VARCHAR(255),
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS pur_suppliers (
	id INTEGER NOT NULL AUTO_INCREMENT,
	name VARCHAR(200) NOT NULL,
	category VARCHAR(20) NOT NULL,
	contact_person VARCHAR(120),
	phone VARCHAR(20),
	email VARCHAR(254),
	gstin VARCHAR(15),
	pan VARCHAR(10),
	address TEXT,
	city VARCHAR(120),
	state VARCHAR(80),
	pincode VARCHAR(6),
	payment_terms_days INTEGER NOT NULL,
	bank_name VARCHAR(120),
	bank_account VARCHAR(30),
	bank_ifsc VARCHAR(11),
	is_active BOOL NOT NULL,
	notes TEXT,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS inv_items (
	id INTEGER NOT NULL AUTO_INCREMENT,
	sku VARCHAR(60) NOT NULL,
	name VARCHAR(200) NOT NULL,
	kind VARCHAR(20) NOT NULL,
	unit VARCHAR(10) NOT NULL,
	product_id INTEGER,
	colour VARCHAR(80),
	size VARCHAR(20),
	hsn VARCHAR(10),
	gst_rate NUMERIC(5, 2) NOT NULL,
	reorder_level NUMERIC(14, 3) NOT NULL,
	reorder_qty NUMERIC(14, 3) NOT NULL,
	avg_cost NUMERIC(12, 2) NOT NULL,
	last_cost NUMERIC(12, 2),
	supplier_id INTEGER,
	is_active BOOL NOT NULL,
	notes TEXT,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (sku),
	FOREIGN KEY(supplier_id) REFERENCES pur_suppliers (id) ON DELETE SET NULL,
	KEY `ix_inv_items_kind` (`kind`),
	KEY `ix_inv_items_supplier_id` (`supplier_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS inv_moves (
	id INTEGER NOT NULL AUTO_INCREMENT,
	item_id INTEGER NOT NULL,
	warehouse_id INTEGER NOT NULL,
	at DATETIME NOT NULL,
	kind VARCHAR(12) NOT NULL,
	quantity NUMERIC(14, 3) NOT NULL,
	unit_cost NUMERIC(12, 2),
	balance NUMERIC(14, 3) NOT NULL,
	ref_type VARCHAR(12),
	ref_id INTEGER,
	ref_label VARCHAR(60),
	note VARCHAR(255),
	user_id INTEGER,
	PRIMARY KEY (id),
	FOREIGN KEY(item_id) REFERENCES inv_items (id) ON DELETE RESTRICT,
	FOREIGN KEY(warehouse_id) REFERENCES inv_warehouses (id) ON DELETE RESTRICT,
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL,
	KEY `ix_inv_moves_at` (`at`),
	KEY `ix_inv_moves_item_id` (`item_id`),
	KEY `ix_inv_moves_warehouse_id` (`warehouse_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS inv_stock (
	id INTEGER NOT NULL AUTO_INCREMENT,
	item_id INTEGER NOT NULL,
	warehouse_id INTEGER NOT NULL,
	on_hand NUMERIC(14, 3) NOT NULL,
	reserved NUMERIC(14, 3) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_inv_stock_item_wh UNIQUE (item_id, warehouse_id),
	FOREIGN KEY(item_id) REFERENCES inv_items (id) ON DELETE CASCADE,
	FOREIGN KEY(warehouse_id) REFERENCES inv_warehouses (id) ON DELETE CASCADE,
	KEY `ix_inv_stock_warehouse_id` (`warehouse_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS inv_reservations (
	id INTEGER NOT NULL AUTO_INCREMENT,
	order_id INTEGER NOT NULL,
	item_id INTEGER NOT NULL,
	warehouse_id INTEGER NOT NULL,
	quantity NUMERIC(14, 3) NOT NULL,
	issued NUMERIC(14, 3) NOT NULL,
	status VARCHAR(10) NOT NULL,
	note VARCHAR(255),
	user_id INTEGER,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(order_id) REFERENCES crm_orders (id) ON DELETE CASCADE,
	FOREIGN KEY(item_id) REFERENCES inv_items (id) ON DELETE RESTRICT,
	FOREIGN KEY(warehouse_id) REFERENCES inv_warehouses (id) ON DELETE RESTRICT,
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL,
	KEY `ix_inv_reservations_item_id` (`item_id`),
	KEY `ix_inv_reservations_order_id` (`order_id`),
	KEY `ix_inv_reservations_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS pur_orders (
	id INTEGER NOT NULL AUTO_INCREMENT,
	number VARCHAR(30) NOT NULL,
	supplier_id INTEGER NOT NULL,
	warehouse_id INTEGER NOT NULL,
	sales_order_id INTEGER,
	status VARCHAR(12) NOT NULL,
	order_date DATE NOT NULL,
	expected_date DATE,
	sent_at DATETIME,
	subtotal NUMERIC(12, 2) NOT NULL,
	tax_total NUMERIC(12, 2) NOT NULL,
	shipping_charge NUMERIC(12, 2) NOT NULL,
	total NUMERIC(12, 2) NOT NULL,
	notes TEXT,
	internal_notes TEXT,
	cancel_reason VARCHAR(255),
	created_by_id INTEGER,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (number),
	FOREIGN KEY(supplier_id) REFERENCES pur_suppliers (id) ON DELETE RESTRICT,
	FOREIGN KEY(warehouse_id) REFERENCES inv_warehouses (id) ON DELETE RESTRICT,
	FOREIGN KEY(sales_order_id) REFERENCES crm_orders (id) ON DELETE SET NULL,
	FOREIGN KEY(created_by_id) REFERENCES users (id) ON DELETE SET NULL,
	KEY `ix_pur_orders_order_date` (`order_date`),
	KEY `ix_pur_orders_sales_order_id` (`sales_order_id`),
	KEY `ix_pur_orders_status` (`status`),
	KEY `ix_pur_orders_supplier_id` (`supplier_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS pur_order_lines (
	id INTEGER NOT NULL AUTO_INCREMENT,
	po_id INTEGER NOT NULL,
	item_id INTEGER,
	description VARCHAR(255) NOT NULL,
	quantity NUMERIC(14, 3) NOT NULL,
	received NUMERIC(14, 3) NOT NULL,
	unit_price NUMERIC(12, 2) NOT NULL,
	gst_rate NUMERIC(5, 2) NOT NULL,
	sort_order INTEGER NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(po_id) REFERENCES pur_orders (id) ON DELETE CASCADE,
	FOREIGN KEY(item_id) REFERENCES inv_items (id) ON DELETE RESTRICT,
	KEY `ix_pur_order_lines_item_id` (`item_id`),
	KEY `ix_pur_order_lines_po_id` (`po_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS pur_receipts (
	id INTEGER NOT NULL AUTO_INCREMENT,
	number VARCHAR(30) NOT NULL,
	po_id INTEGER NOT NULL,
	supplier_id INTEGER NOT NULL,
	warehouse_id INTEGER NOT NULL,
	received_on DATE NOT NULL,
	supplier_invoice_no VARCHAR(60),
	note VARCHAR(255),
	created_by_id INTEGER,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (number),
	FOREIGN KEY(po_id) REFERENCES pur_orders (id) ON DELETE RESTRICT,
	FOREIGN KEY(supplier_id) REFERENCES pur_suppliers (id) ON DELETE RESTRICT,
	FOREIGN KEY(warehouse_id) REFERENCES inv_warehouses (id) ON DELETE RESTRICT,
	FOREIGN KEY(created_by_id) REFERENCES users (id) ON DELETE SET NULL,
	KEY `ix_pur_receipts_po_id` (`po_id`),
	KEY `ix_pur_receipts_received_on` (`received_on`),
	KEY `ix_pur_receipts_supplier_id` (`supplier_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS pur_bills (
	id INTEGER NOT NULL AUTO_INCREMENT,
	supplier_id INTEGER NOT NULL,
	po_id INTEGER,
	receipt_id INTEGER,
	bill_no VARCHAR(60) NOT NULL,
	bill_date DATE NOT NULL,
	due_date DATE,
	taxable NUMERIC(12, 2) NOT NULL,
	tax NUMERIC(12, 2) NOT NULL,
	other_charges NUMERIC(12, 2) NOT NULL,
	total NUMERIC(12, 2) NOT NULL,
	paid NUMERIC(12, 2) NOT NULL,
	notes VARCHAR(255),
	created_by_id INTEGER,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_pur_bill_supplier_no UNIQUE (supplier_id, bill_no),
	FOREIGN KEY(supplier_id) REFERENCES pur_suppliers (id) ON DELETE RESTRICT,
	FOREIGN KEY(po_id) REFERENCES pur_orders (id) ON DELETE SET NULL,
	UNIQUE (receipt_id),
	FOREIGN KEY(receipt_id) REFERENCES pur_receipts (id) ON DELETE SET NULL,
	FOREIGN KEY(created_by_id) REFERENCES users (id) ON DELETE SET NULL,
	KEY `ix_pur_bills_bill_date` (`bill_date`),
	KEY `ix_pur_bills_due_date` (`due_date`),
	KEY `ix_pur_bills_po_id` (`po_id`),
	KEY `ix_pur_bills_supplier_id` (`supplier_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS pur_receipt_lines (
	id INTEGER NOT NULL AUTO_INCREMENT,
	receipt_id INTEGER NOT NULL,
	po_line_id INTEGER NOT NULL,
	item_id INTEGER,
	quantity NUMERIC(14, 3) NOT NULL,
	rejected NUMERIC(14, 3) NOT NULL,
	unit_cost NUMERIC(12, 2) NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(receipt_id) REFERENCES pur_receipts (id) ON DELETE CASCADE,
	FOREIGN KEY(po_line_id) REFERENCES pur_order_lines (id) ON DELETE RESTRICT,
	FOREIGN KEY(item_id) REFERENCES inv_items (id) ON DELETE RESTRICT,
	KEY `ix_pur_receipt_lines_receipt_id` (`receipt_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS pur_bill_payments (
	id INTEGER NOT NULL AUTO_INCREMENT,
	bill_id INTEGER NOT NULL,
	paid_on DATE NOT NULL,
	amount NUMERIC(12, 2) NOT NULL,
	mode VARCHAR(12) NOT NULL,
	reference VARCHAR(80),
	note VARCHAR(255),
	created_by_id INTEGER,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(bill_id) REFERENCES pur_bills (id) ON DELETE CASCADE,
	FOREIGN KEY(created_by_id) REFERENCES users (id) ON DELETE SET NULL,
	KEY `ix_pur_bill_payments_bill_id` (`bill_id`),
	KEY `ix_pur_bill_payments_paid_on` (`paid_on`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
