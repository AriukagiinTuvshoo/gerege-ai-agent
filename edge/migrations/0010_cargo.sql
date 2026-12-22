CREATE TABLE IF NOT EXISTS cargo_packages (
  id INTEGER PRIMARY KEY,
  page_id TEXT NOT NULL REFERENCES shops(id),
  tracking_code TEXT NOT NULL,
  customer_name TEXT NOT NULL DEFAULT '',
  phone TEXT NOT NULL DEFAULT '',
  location TEXT NOT NULL DEFAULT '',
  weight_kg REAL NOT NULL DEFAULT 0 CHECK(weight_kg>=0),
  price_amount INTEGER NOT NULL DEFAULT 0 CHECK(price_amount>=0),
  status TEXT NOT NULL CHECK(status IN ('IN_TRANSIT','ARRIVED_UB','PAID','DELIVERED')),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  arrived_at TEXT, delivered_at TEXT,
  UNIQUE(page_id,tracking_code)
);
CREATE INDEX IF NOT EXISTS cargo_by_page ON cargo_packages(page_id,id);
CREATE INDEX IF NOT EXISTS cargo_by_status ON cargo_packages(page_id,status,id);
