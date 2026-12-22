CREATE TABLE IF NOT EXISTS executive_settings (
 shop TEXT PRIMARY KEY REFERENCES shops(id),
 report_time TEXT NOT NULL DEFAULT '08:30',
 chat_id TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS campaign_drafts (
 id INTEGER PRIMARY KEY AUTOINCREMENT, shop TEXT NOT NULL REFERENCES shops(id),
 title TEXT NOT NULL, message TEXT NOT NULL, target_segment TEXT NOT NULL, channel TEXT NOT NULL,
 created_at INTEGER NOT NULL DEFAULT(unixepoch()), UNIQUE(shop,title,message,target_segment,channel)
);
CREATE TABLE IF NOT EXISTS office_activity (
 id INTEGER PRIMARY KEY AUTOINCREMENT, shop TEXT NOT NULL REFERENCES shops(id),
 action TEXT NOT NULL, created INTEGER NOT NULL DEFAULT(unixepoch())
);
CREATE INDEX IF NOT EXISTS office_activity_by_shop ON office_activity(shop,id);
CREATE TRIGGER IF NOT EXISTS office_order_created AFTER INSERT ON shop_orders
BEGIN INSERT INTO office_activity(shop,action) VALUES(new.shop_id,'order.created'); END;
CREATE TRIGGER IF NOT EXISTS office_order_changed AFTER UPDATE OF status ON shop_orders
WHEN new.status<>old.status
BEGIN INSERT INTO office_activity(shop,action) VALUES(new.shop_id,'order.'||new.status); END;
CREATE TRIGGER IF NOT EXISTS office_catalog_changed AFTER UPDATE OF catalog ON shops
WHEN new.catalog<>old.catalog
BEGIN INSERT INTO office_activity(shop,action) VALUES(new.id,'catalog.updated'); END;