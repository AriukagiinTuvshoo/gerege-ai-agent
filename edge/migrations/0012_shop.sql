CREATE INDEX IF NOT EXISTS fb_threads ON fb_inbox(shop_id,sender,created);
CREATE VIEW IF NOT EXISTS channel_messages AS
 SELECT shop_id AS shop,'facebook:'||sender AS sender_id,text AS message,created,'facebook' AS provider,mid AS event_id FROM fb_inbox
 UNION ALL
 SELECT shop,provider||':'||sender,message,created,provider,event_id FROM bridge_events;
CREATE TABLE IF NOT EXISTS retention_rules (
  shop TEXT NOT NULL REFERENCES shops(id), rule_type TEXT NOT NULL,
  delay_hours INTEGER NOT NULL CHECK(delay_hours BETWEEN 1 AND 720), message TEXT NOT NULL,
  is_active INTEGER NOT NULL CHECK(is_active IN (0,1)), PRIMARY KEY(shop,rule_type)
);
