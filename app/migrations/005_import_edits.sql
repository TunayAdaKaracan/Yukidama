-- The import editor: what you changed in a file before adding it (names, categories, links to payments, transfers, ticks).
ALTER TABLE import_batch ADD COLUMN edits TEXT NOT NULL DEFAULT '{}';
