CREATE TABLE IF NOT EXISTS daily_dispatch(
 shop TEXT NOT NULL REFERENCES shops(id), day TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN('sending','sent','review')),
 created INTEGER NOT NULL DEFAULT(unixepoch()),PRIMARY KEY(shop,day)
);
