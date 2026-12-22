CREATE TABLE IF NOT EXISTS comment_rules (
 id INTEGER PRIMARY KEY AUTOINCREMENT, page_id TEXT NOT NULL REFERENCES shops(id),
 name TEXT NOT NULL,post_id TEXT NOT NULL,keyword_pattern TEXT NOT NULL,
 public_reply_text TEXT NOT NULL,dm_message_text TEXT NOT NULL,
 cta_button_text TEXT NOT NULL,cta_url TEXT NOT NULL,
 is_active INTEGER NOT NULL DEFAULT 0 CHECK(is_active IN(0,1)),
 created_at INTEGER NOT NULL DEFAULT(unixepoch()), UNIQUE(page_id,id)
);
CREATE TABLE IF NOT EXISTS referral_links (
 id INTEGER PRIMARY KEY AUTOINCREMENT,page_id TEXT NOT NULL REFERENCES shops(id),
 automation_id INTEGER,title TEXT NOT NULL,target_url TEXT NOT NULL,code TEXT NOT NULL UNIQUE,
 clicks INTEGER NOT NULL DEFAULT 0,created_at INTEGER NOT NULL DEFAULT(unixepoch()),
 FOREIGN KEY(page_id,automation_id) REFERENCES comment_rules(page_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS referral_ownership ON referral_links(page_id,automation_id);
