CREATE TABLE IF NOT EXISTS shop_orders (
    id TEXT PRIMARY KEY,
    shop_id TEXT NOT NULL REFERENCES shops(id),
    request_key TEXT NOT NULL,
    revision INTEGER NOT NULL,
    name TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK(qty BETWEEN 1 AND 10000),
    amount INTEGER NOT NULL CHECK(amount > 0),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','creating','invoiced','paid','cancelled','review')),
    created INTEGER NOT NULL DEFAULT (unixepoch()),
    callback_ref TEXT UNIQUE,
    invoice_id TEXT UNIQUE,
    merchant_code TEXT,
    qr_text TEXT,
    payment_id TEXT UNIQUE,
    paid_at INTEGER,
    UNIQUE(shop_id,request_key),
    CHECK(status <> 'paid' OR (invoice_id IS NOT NULL AND payment_id IS NOT NULL AND paid_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS shop_orders_recent ON shop_orders(shop_id, created DESC, id DESC);
