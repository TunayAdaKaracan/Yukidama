-- reminders as notifications in the browser (Web Push) instead of Discord. ntfy stays.
DELETE FROM channel WHERE kind = 'discord';
-- one row per browser that said yes. The same browser signed up again (by someone else on a shared computer) moves over.
CREATE TABLE push_device (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
  endpoint_hash TEXT NOT NULL UNIQUE, sealed TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now')), last_error TEXT NOT NULL DEFAULT '');
CREATE INDEX push_device_user ON push_device(user_id);
