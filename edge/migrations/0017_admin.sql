-- Revision history inside D1 only. Full database recovery requires D1 Time Travel.
CREATE TABLE IF NOT EXISTS catalog_snapshots (
 shop TEXT NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
 revision INTEGER NOT NULL CHECK(revision>=0),
 catalog TEXT NOT NULL CHECK(json_valid(catalog)),
 created INTEGER NOT NULL DEFAULT(unixepoch()),
 PRIMARY KEY(shop,revision)
);
CREATE TRIGGER IF NOT EXISTS keep_previous_catalog AFTER UPDATE OF catalog ON shops
WHEN OLD.catalog<>NEW.catalog
BEGIN
 INSERT INTO catalog_snapshots(shop,revision,catalog) VALUES(OLD.id,OLD.revision,OLD.catalog)
 ON CONFLICT(shop,revision) DO NOTHING;
 DELETE FROM catalog_snapshots WHERE shop=OLD.id AND revision NOT IN
   (SELECT revision FROM catalog_snapshots WHERE shop=OLD.id ORDER BY revision DESC LIMIT 20);
END;