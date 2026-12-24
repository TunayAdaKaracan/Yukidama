-- ================================================= people
CREATE TABLE user (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, display_name TEXT NOT NULL DEFAULT '',
  password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('owner','admin','user')),
  prefs_json TEXT NOT NULL DEFAULT '{}', disabled INTEGER NOT NULL DEFAULT 0,
  synced_on TEXT,                                 -- the person's local date their repeating payments were last brought up to date
  created_at TEXT NOT NULL DEFAULT (datetime('now')), last_login_at TEXT, last_active_at TEXT);
CREATE TABLE session (
  id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, csrf TEXT NOT NULL,
  ip TEXT, user_agent TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now')), last_seen_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE INDEX session_user ON session(user_id);
CREATE TABLE invite (
  code TEXT PRIMARY KEY, created_by INTEGER REFERENCES user(id) ON DELETE SET NULL, uses_left INTEGER NOT NULL,
  expires_at TEXT, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE reset_link (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, expires_at TEXT NOT NULL);
CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL DEFAULT (datetime('now')), actor_id INTEGER REFERENCES user(id) ON DELETE SET NULL,
  action TEXT NOT NULL, details_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE setting (key TEXT PRIMARY KEY, value TEXT NOT NULL);

-- ================================================= money. Every amount is a whole number of the smallest unit (cents).
CREATE TABLE account (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('cash','bank','savings','credit_card','asset')), currency TEXT NOT NULL,
  opening_balance INTEGER NOT NULL DEFAULT 0, opening_date TEXT NOT NULL,
  is_everyday INTEGER NOT NULL DEFAULT 1, in_net_worth INTEGER NOT NULL DEFAULT 1, credit_limit INTEGER,
  color TEXT NOT NULL DEFAULT 'ice', sort INTEGER NOT NULL DEFAULT 0, archived_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE INDEX account_user ON account(user_id);
CREATE TABLE category (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
  parent_id INTEGER REFERENCES category(id) ON DELETE SET NULL, name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('expense','income')), type TEXT CHECK (type IN ('need','want','saving')),
  icon TEXT NOT NULL DEFAULT 'paw', color TEXT NOT NULL DEFAULT 'ice', sort INTEGER NOT NULL DEFAULT 0, archived_at TEXT);
CREATE INDEX category_user ON category(user_id);
CREATE TABLE tag (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, name TEXT NOT NULL,
  color TEXT NOT NULL DEFAULT 'ice', UNIQUE (user_id, name));
CREATE TABLE payee (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, name TEXT NOT NULL,
  key TEXT NOT NULL, UNIQUE (user_id, key));

CREATE TABLE schedule (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('income','bill','subscription','transfer')), name TEXT NOT NULL,
  account_id INTEGER NOT NULL REFERENCES account(id), to_account_id INTEGER REFERENCES account(id),
  category_id INTEGER REFERENCES category(id) ON DELETE SET NULL,
  is_estimate INTEGER NOT NULL DEFAULT 0, every_n INTEGER NOT NULL DEFAULT 1 CHECK (every_n BETWEEN 1 AND 100),
  unit TEXT NOT NULL CHECK (unit IN ('day','week','month','year')), anchor_date TEXT NOT NULL,
  from_date TEXT NOT NULL,                        -- no payments are made up before this date
  shift TEXT NOT NULL DEFAULT 'none' CHECK (shift IN ('none','before','after')), autopay INTEGER NOT NULL DEFAULT 0,
  ends_on TEXT, paused_at TEXT, cancelled_at TEXT, trial_ends_on TEXT, url TEXT NOT NULL DEFAULT '',
  rating INTEGER CHECK (rating BETWEEN 1 AND 5), notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE INDEX schedule_user ON schedule(user_id);
CREATE TABLE schedule_price (
  schedule_id INTEGER NOT NULL REFERENCES schedule(id) ON DELETE CASCADE, from_date TEXT NOT NULL, amount INTEGER NOT NULL,
  PRIMARY KEY (schedule_id, from_date));
CREATE TABLE occurrence (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
  schedule_id INTEGER NOT NULL REFERENCES schedule(id) ON DELETE CASCADE, original_due TEXT NOT NULL, due_on TEXT NOT NULL,
  amount INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'due' CHECK (status IN ('due','paid','skipped')),
  edited INTEGER NOT NULL DEFAULT 0,              -- changed by hand: price changes leave it alone
  UNIQUE (schedule_id, original_due));
CREATE INDEX occurrence_user ON occurrence(user_id, due_on);

CREATE TABLE tx (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('expense','income','transfer','adjustment')), date TEXT NOT NULL,
  account_id INTEGER NOT NULL REFERENCES account(id), amount INTEGER NOT NULL,   -- a refund is a negative expense
  to_account_id INTEGER REFERENCES account(id), to_amount INTEGER,
  payee_id INTEGER REFERENCES payee(id) ON DELETE SET NULL, note TEXT NOT NULL DEFAULT '',
  occurrence_id INTEGER REFERENCES occurrence(id) ON DELETE SET NULL, settles INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now')), updated_at TEXT NOT NULL DEFAULT (datetime('now')), deleted_at TEXT,
  CHECK ((kind = 'transfer') = (to_account_id IS NOT NULL)), CHECK (to_account_id IS NULL OR to_account_id != account_id));
CREATE INDEX tx_user_date ON tx(user_id, date);
CREATE INDEX tx_account ON tx(account_id, date);
CREATE INDEX tx_to_account ON tx(to_account_id, date);
CREATE INDEX tx_occurrence ON tx(occurrence_id);
CREATE TABLE tx_split (
  id INTEGER PRIMARY KEY, tx_id INTEGER NOT NULL REFERENCES tx(id) ON DELETE CASCADE,
  category_id INTEGER REFERENCES category(id) ON DELETE SET NULL, amount INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '');
CREATE INDEX split_tx ON tx_split(tx_id);
CREATE INDEX split_category ON tx_split(category_id);
CREATE TABLE tx_tag (tx_id INTEGER NOT NULL REFERENCES tx(id) ON DELETE CASCADE,
  tag_id INTEGER NOT NULL REFERENCES tag(id) ON DELETE CASCADE, PRIMARY KEY (tx_id, tag_id));
CREATE VIRTUAL TABLE tx_fts USING fts5(body, tokenize = 'unicode61 remove_diacritics 2');
CREATE TRIGGER tx_fts_gone AFTER DELETE ON tx BEGIN DELETE FROM tx_fts WHERE rowid = old.id; END;

-- what each transaction does to each account's balance (a transfer has two sides)
CREATE VIEW movement AS
  SELECT id AS tx_id, user_id, account_id, date, CASE WHEN kind IN ('income','adjustment') THEN amount ELSE -amount END AS delta
    FROM tx WHERE deleted_at IS NULL
  UNION ALL SELECT id, user_id, to_account_id, date, to_amount FROM tx WHERE kind = 'transfer' AND deleted_at IS NULL;

CREATE TABLE budget (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
  category_id INTEGER REFERENCES category(id) ON DELETE CASCADE,   -- NULL = the whole month
  amount INTEGER NOT NULL CHECK (amount >= 0), rollover INTEGER NOT NULL DEFAULT 0 CHECK (rollover IN (0, 1, 2)),
  from_month TEXT NOT NULL, to_month TEXT);
CREATE INDEX budget_user ON budget(user_id);
CREATE TABLE budget_override (
  budget_id INTEGER NOT NULL REFERENCES budget(id) ON DELETE CASCADE, month TEXT NOT NULL, amount INTEGER NOT NULL,
  PRIMARY KEY (budget_id, month));
