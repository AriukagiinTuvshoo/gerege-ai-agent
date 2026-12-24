CREATE TABLE IF NOT EXISTS telegram_bots(
 shop TEXT PRIMARY KEY REFERENCES shops(id),
 bot_id TEXT NOT NULL UNIQUE, username TEXT NOT NULL,
 ciphertext TEXT NOT NULL, digest TEXT NOT NULL UNIQUE,
 state TEXT NOT NULL CHECK(state IN ('setting','active','paused')),
 updated INTEGER NOT NULL DEFAULT(unixepoch())
);
CREATE TABLE IF NOT EXISTS telegram_quotes(
 shop TEXT NOT NULL REFERENCES telegram_bots(shop) ON DELETE CASCADE,
 sender TEXT NOT NULL, event_id TEXT NOT NULL,
 name TEXT NOT NULL, qty INTEGER NOT NULL, amount INTEGER NOT NULL,
 revision INTEGER NOT NULL, request_key TEXT NOT NULL UNIQUE,
 expires INTEGER NOT NULL, PRIMARY KEY(shop,sender)
);
CREATE TABLE IF NOT EXISTS telegram_delivery(
 shop TEXT NOT NULL REFERENCES shops(id), event_id TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('reserved','sent','unknown','held','failed')),
 updated INTEGER NOT NULL DEFAULT(unixepoch()), PRIMARY KEY(shop,event_id)
);
CREATE INDEX IF NOT EXISTS telegram_delivery_recent ON telegram_delivery(shop,updated DESC);
