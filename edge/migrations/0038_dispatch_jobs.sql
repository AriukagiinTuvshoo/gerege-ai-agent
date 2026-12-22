-- Only verified webhook rows opt into this view. Existing and disabled inbox
-- rows are never scanned for retroactive delivery.
CREATE TABLE IF NOT EXISTS fb_jobs (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, shop TEXT NOT NULL REFERENCES shops(id),
 page TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('message','comment')),
 mid TEXT NOT NULL, sender TEXT NOT NULL, created INTEGER NOT NULL,
 state TEXT NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','working','sent','failed','skipped','unknown')),
 updated INTEGER NOT NULL DEFAULT(unixepoch()), UNIQUE(page,kind,mid)
);
CREATE INDEX IF NOT EXISTS jobs_pending ON fb_jobs(state,seq);
CREATE INDEX IF NOT EXISTS jobs_thread ON fb_jobs(shop,page,kind,sender,state,seq);
CREATE VIEW IF NOT EXISTS fb_ingress AS
 SELECT NULL AS page,NULL AS kind,NULL AS mid,NULL AS post,NULL AS sender,NULL AS text,NULL AS created WHERE 0;
CREATE TRIGGER IF NOT EXISTS enqueue_message INSTEAD OF INSERT ON fb_ingress WHEN NEW.kind='message'
BEGIN
 INSERT INTO fb_inbox(shop_id,page_id,mid,sender,text,created)
 SELECT shop_id,page_id,NEW.mid,NEW.sender,NEW.text,NEW.created FROM fb_pages
 WHERE page_id=NEW.page AND status='active' ON CONFLICT(page_id,mid) DO NOTHING;
 INSERT INTO fb_jobs(shop,page,kind,mid,sender,created)
 SELECT shop_id,page_id,NEW.kind,NEW.mid,NEW.sender,NEW.created FROM fb_pages
 WHERE page_id=NEW.page AND status='active' AND changes()=1;
END;
CREATE TRIGGER IF NOT EXISTS enqueue_comment INSTEAD OF INSERT ON fb_ingress WHEN NEW.kind='comment'
BEGIN
 INSERT INTO fb_comments(shop_id,page_id,comment_id,post_id,sender,text,created)
 SELECT shop_id,page_id,NEW.mid,NEW.post,NEW.sender,NEW.text,NEW.created FROM fb_pages
 WHERE page_id=NEW.page AND status='active' ON CONFLICT(page_id,comment_id) DO NOTHING;
 INSERT INTO fb_jobs(shop,page,kind,mid,sender,created)
 SELECT shop_id,page_id,NEW.kind,NEW.mid,NEW.sender,NEW.created FROM fb_pages
 WHERE page_id=NEW.page AND status='active' AND changes()=1;
END;
