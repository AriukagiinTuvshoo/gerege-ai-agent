CREATE TABLE IF NOT EXISTS shop_profiles(
 shop TEXT PRIMARY KEY REFERENCES shops(id), data TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(data)),
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN(0,1))
);
CREATE TABLE IF NOT EXISTS operator_messages(
 shop TEXT NOT NULL REFERENCES shops(id),sender TEXT NOT NULL,mid TEXT NOT NULL,
 content TEXT NOT NULL,created INTEGER NOT NULL DEFAULT(unixepoch()), PRIMARY KEY(shop,mid)
);
CREATE INDEX IF NOT EXISTS operator_thread ON operator_messages(shop,sender,created);
