CREATE TABLE IF NOT EXISTS bridge_events (
  shop TEXT NOT NULL REFERENCES shops(id),
  provider TEXT NOT NULL CHECK(provider IN ('telegram','manychat')),
  event_id TEXT NOT NULL,
  sender TEXT NOT NULL,
  message TEXT NOT NULL,
  reply TEXT,
  created INTEGER NOT NULL,
  PRIMARY KEY(shop,provider,event_id)
);
CREATE INDEX IF NOT EXISTS bridge_history ON bridge_events(shop,provider,sender,created);
