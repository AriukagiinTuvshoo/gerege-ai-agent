CREATE TABLE IF NOT EXISTS page_checks(
 id INTEGER PRIMARY KEY, shop TEXT NOT NULL REFERENCES shops(id),page TEXT NOT NULL,
 post TEXT, created INTEGER NOT NULL DEFAULT(unixepoch()), checked INTEGER,
 status TEXT NOT NULL DEFAULT 'queued',messages INTEGER,feed INTEGER,post_ok INTEGER
);
CREATE INDEX IF NOT EXISTS page_checks_status ON page_checks(status,id);
