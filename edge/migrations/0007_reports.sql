CREATE TABLE IF NOT EXISTS lead_details (
  order_id TEXT PRIMARY KEY REFERENCES shop_orders(id) ON DELETE CASCADE,
  stage TEXT NOT NULL DEFAULT 'шинэ' CHECK(length(stage) BETWEEN 1 AND 40),
  notes TEXT NOT NULL DEFAULT '' CHECK(length(notes) <= 1500)
);
CREATE INDEX IF NOT EXISTS invoices_recent ON shop_orders(shop_id,created DESC,id DESC)
  WHERE invoice_id IS NOT NULL;
