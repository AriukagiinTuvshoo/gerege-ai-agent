ALTER TABLE autopilot ADD COLUMN draft INTEGER NOT NULL DEFAULT 0 CHECK(draft IN (0,1) AND draft+enabled<=1);
