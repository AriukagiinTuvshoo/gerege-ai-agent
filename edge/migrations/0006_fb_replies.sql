CREATE TABLE IF NOT EXISTS fb_replies (
 shop_id TEXT NOT NULL REFERENCES shops(id), page_id TEXT NOT NULL, mid TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('pending','sent','unconfirmed')),
 created INTEGER NOT NULL, PRIMARY KEY(page_id,mid)
);
CREATE INDEX IF NOT EXISTS fb_reply_owner ON fb_replies(shop_id,created);
CREATE TABLE IF NOT EXISTS fb_comments (
 shop_id TEXT NOT NULL REFERENCES shops(id), page_id TEXT NOT NULL, comment_id TEXT NOT NULL,
 post_id TEXT NOT NULL, sender TEXT NOT NULL, text TEXT NOT NULL, created INTEGER NOT NULL,
 PRIMARY KEY(page_id,comment_id)
);
CREATE INDEX IF NOT EXISTS fb_comment_owner ON fb_comments(shop_id,created);
