CREATE TABLE storefronts (
 shop_id TEXT PRIMARY KEY REFERENCES shops(id) ON DELETE CASCADE,
 slug TEXT NOT NULL UNIQUE,
 enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
 site TEXT NOT NULL DEFAULT '',
 version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE store_contacts (
 order_id TEXT PRIMARY KEY REFERENCES shop_orders(id) ON DELETE CASCADE,
 shop_id TEXT NOT NULL REFERENCES shops(id),
 phone TEXT NOT NULL,
 customer_name TEXT NOT NULL,
 channel TEXT NOT NULL CHECK(channel IN ('web','qr'))
);
CREATE INDEX store_contacts_shop ON store_contacts(shop_id,order_id);
