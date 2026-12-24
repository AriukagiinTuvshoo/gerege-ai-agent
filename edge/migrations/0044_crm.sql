CREATE TABLE crm_stock (
 shop_id TEXT NOT NULL REFERENCES shops(id), name TEXT NOT NULL,
 remaining INTEGER NOT NULL CHECK(remaining>=0), version INTEGER NOT NULL DEFAULT 1,
 PRIMARY KEY(shop_id,name)
);
CREATE TABLE crm_reserved (
 order_id TEXT PRIMARY KEY REFERENCES shop_orders(id) ON DELETE CASCADE
);
-- Only a newly inserted order reserves units. ON CONFLICT DO NOTHING replays do not fire.
CREATE TRIGGER reserve_after_order AFTER INSERT ON shop_orders
WHEN NEW.status <> 'cancelled' AND EXISTS(SELECT 1 FROM crm_stock WHERE shop_id=NEW.shop_id AND name=NEW.name)
BEGIN
 SELECT CASE WHEN (SELECT remaining FROM crm_stock WHERE shop_id=NEW.shop_id AND name=NEW.name)<NEW.qty
 THEN RAISE(ABORT,'stock_unavailable') END;
 UPDATE crm_stock SET remaining=remaining-NEW.qty,version=version+1 WHERE shop_id=NEW.shop_id AND name=NEW.name;
 INSERT INTO crm_reserved(order_id) VALUES(NEW.id);
END;
CREATE TRIGGER release_on_cancel AFTER UPDATE OF status ON shop_orders
WHEN OLD.status='pending' AND NEW.status='cancelled' AND EXISTS(SELECT 1 FROM crm_reserved WHERE order_id=NEW.id)
BEGIN
 UPDATE crm_stock SET remaining=remaining+NEW.qty,version=version+1 WHERE shop_id=NEW.shop_id AND name=NEW.name;
 DELETE FROM crm_reserved WHERE order_id=NEW.id;
END;
CREATE TABLE crm_people (
 id TEXT PRIMARY KEY, shop_id TEXT NOT NULL REFERENCES shops(id), kind TEXT NOT NULL CHECK(kind IN ('customer','staff')),
 name TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1, archived INTEGER NOT NULL DEFAULT 0,
 UNIQUE(shop_id,id)
);
CREATE INDEX crm_directory ON crm_people(shop_id,archived,kind,name);
CREATE UNIQUE INDEX crm_phone ON crm_people(shop_id,kind,phone) WHERE archived=0 AND phone<>'';
CREATE TABLE crm_links (
 order_id TEXT PRIMARY KEY REFERENCES shop_orders(id) ON DELETE CASCADE,
 shop_id TEXT NOT NULL REFERENCES shops(id), customer_id TEXT, staff_id TEXT, version INTEGER NOT NULL DEFAULT 1,
 FOREIGN KEY(shop_id,customer_id) REFERENCES crm_people(shop_id,id),
 FOREIGN KEY(shop_id,staff_id) REFERENCES crm_people(shop_id,id)
);
CREATE INDEX crm_staff ON crm_links(shop_id,staff_id);
CREATE INDEX crm_customer ON crm_links(shop_id,customer_id);
