-- Milestones 9–11: other currencies, receipts, rules, bank files, API keys, reminders, the calendar link.
-- Every amount the reports use (tx.amount, tx_split.amount, occurrence.amount) is in the person's main currency, at the rate of
-- that day. from_amount / to_amount are what left and reached the accounts, in the accounts' own currencies.
ALTER TABLE tx ADD COLUMN from_amount INTEGER;                     -- NULL = the account uses the main currency, so it's `amount`
ALTER TABLE tx ADD COLUMN import_id INTEGER REFERENCES import_batch(id) ON DELETE SET NULL;
ALTER TABLE tx ADD COLUMN import_hash TEXT;
ALTER TABLE tx_split ADD COLUMN from_amount INTEGER;
ALTER TABLE schedule ADD COLUMN currency TEXT;                     -- NULL = the main one; otherwise schedule_price is in this one
CREATE INDEX tx_import ON tx(import_id);
CREATE INDEX tx_payee ON tx(payee_id);
DROP VIEW movement;
CREATE VIEW movement AS
  SELECT id AS tx_id, user_id, account_id, date, coalesce(from_amount, amount) * CASE WHEN kind IN ('income','adjustment') THEN 1 ELSE -1 END AS delta
    FROM tx WHERE deleted_at IS NULL
  UNION ALL SELECT id, user_id, to_account_id, date, to_amount FROM tx WHERE kind = 'transfer' AND deleted_at IS NULL;

CREATE TABLE fx_rate (currency TEXT NOT NULL, date TEXT NOT NULL, per_eur REAL NOT NULL, PRIMARY KEY (currency, date)) WITHOUT ROWID;
CREATE TABLE my_rate (                                             -- typed by hand, wins over the official one
  user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, currency TEXT NOT NULL, rate REAL NOT NULL CHECK (rate > 0),
  PRIMARY KEY (user_id, currency));

CREATE TABLE rule (                                                -- "the name contains … → this category"
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, text TEXT NOT NULL,
  category_id INTEGER REFERENCES category(id) ON DELETE CASCADE, rename TEXT NOT NULL DEFAULT '',
  other_account_id INTEGER REFERENCES account(id) ON DELETE CASCADE,   -- bank files: it's a transfer from or to this account
  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE INDEX rule_user ON rule(user_id);
CREATE TABLE import_batch (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
  account_id INTEGER NOT NULL REFERENCES account(id) ON DELETE CASCADE, name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','done')),
  data TEXT NOT NULL DEFAULT '', mapping TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE INDEX import_user ON import_batch(user_id);
CREATE TABLE import_profile (                                      -- the columns of a bank's files, remembered by their header
  user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, header TEXT NOT NULL, mapping TEXT NOT NULL, PRIMARY KEY (user_id, header));

CREATE TABLE receipt (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, tx_id INTEGER REFERENCES tx(id) ON DELETE SET NULL,
  file TEXT NOT NULL UNIQUE, width INTEGER NOT NULL, height INTEGER NOT NULL, size INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE INDEX receipt_tx ON receipt(tx_id);
CREATE INDEX receipt_user ON receipt(user_id);

CREATE TABLE api_key (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, name TEXT NOT NULL, hash TEXT NOT NULL UNIQUE,
  can_read INTEGER NOT NULL DEFAULT 0, can_write INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT (datetime('now')), last_used_at TEXT);
CREATE INDEX api_key_user ON api_key(user_id);

CREATE TABLE notification (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, key TEXT NOT NULL, icon TEXT NOT NULL, url TEXT NOT NULL,
  text TEXT NOT NULL, plain TEXT NOT NULL,                         -- with amounts (only shown here), and without (safe to send away)
  created_at TEXT NOT NULL DEFAULT (datetime('now')), seen_at TEXT, sent_at TEXT, UNIQUE (user_id, key));
CREATE TABLE channel (
  user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, kind TEXT NOT NULL CHECK (kind IN ('discord','ntfy')), sealed TEXT NOT NULL,
  last_error TEXT NOT NULL DEFAULT '', PRIMARY KEY (user_id, kind));
CREATE TABLE calendar_link (
  user_id INTEGER PRIMARY KEY REFERENCES user(id) ON DELETE CASCADE, hash TEXT NOT NULL UNIQUE, amounts INTEGER NOT NULL DEFAULT 0);
