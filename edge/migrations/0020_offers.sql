CREATE TABLE IF NOT EXISTS bot_offers (
 shop TEXT NOT NULL REFERENCES shops(id),page TEXT NOT NULL,post TEXT NOT NULL,product TEXT NOT NULL,
 price INTEGER NOT NULL CHECK(price>0),starts INTEGER NOT NULL,ends INTEGER NOT NULL CHECK(ends>starts),
 revision INTEGER NOT NULL, PRIMARY KEY(shop,page,post,product)
);
