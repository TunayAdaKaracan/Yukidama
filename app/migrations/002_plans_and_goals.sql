-- foreign_keys: off
-- Milestones 5–8: installments, loans, card statements (all of them are schedules too), goals, the wishlist, dismissed insights.
CREATE TABLE schedule_new (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('income','bill','subscription','transfer','installment','loan','card')), name TEXT NOT NULL,
  account_id INTEGER NOT NULL REFERENCES account(id), to_account_id INTEGER REFERENCES account(id),
  category_id INTEGER REFERENCES category(id) ON DELETE SET NULL,
  is_estimate INTEGER NOT NULL DEFAULT 0, every_n INTEGER NOT NULL DEFAULT 1 CHECK (every_n BETWEEN 1 AND 100),
  unit TEXT NOT NULL CHECK (unit IN ('day','week','month','year')), anchor_date TEXT NOT NULL, from_date TEXT NOT NULL,
  shift TEXT NOT NULL DEFAULT 'none' CHECK (shift IN ('none','before','after')), autopay INTEGER NOT NULL DEFAULT 0,
  ends_on TEXT, paused_at TEXT, cancelled_at TEXT, trial_ends_on TEXT, url TEXT NOT NULL DEFAULT '',
  rating INTEGER CHECK (rating BETWEEN 1 AND 5), notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT (datetime('now')),
  total_count INTEGER, first_number INTEGER NOT NULL DEFAULT 1,  -- installments and loans: 12 payments, tracked from number 4 on
  cash_price INTEGER,                                            -- what it would have cost paid at once: the rest is the extra cost
  interest_bp INTEGER);                                          -- loans: yearly interest in hundredths of a percent
INSERT INTO schedule_new (id, user_id, kind, name, account_id, to_account_id, category_id, is_estimate, every_n, unit, anchor_date, from_date, shift,
    autopay, ends_on, paused_at, cancelled_at, trial_ends_on, url, rating, notes, created_at)
  SELECT id, user_id, kind, name, account_id, to_account_id, category_id, is_estimate, every_n, unit, anchor_date, from_date, shift,
    autopay, ends_on, paused_at, cancelled_at, trial_ends_on, url, rating, notes, created_at FROM schedule;
DROP TABLE schedule;
ALTER TABLE schedule_new RENAME TO schedule;
CREATE INDEX schedule_user ON schedule(user_id);

-- A card with a statement day gets a hidden schedule of kind 'card'. Its occurrences are the bills:
-- original_due = the day the statement closed, due_on = the day it has to be paid.
ALTER TABLE account ADD COLUMN statement_day INTEGER CHECK (statement_day BETWEEN 1 AND 31);
ALTER TABLE account ADD COLUMN due_day INTEGER CHECK (due_day BETWEEN 1 AND 31);
ALTER TABLE account ADD COLUMN statement_from TEXT;

CREATE TABLE goal (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'goal' CHECK (kind IN ('goal','emergency','yearly')), icon TEXT NOT NULL DEFAULT 'snow', color TEXT NOT NULL DEFAULT 'ice',
  account_id INTEGER NOT NULL REFERENCES account(id), target_amount INTEGER NOT NULL, target_date TEXT,
  months INTEGER CHECK (months BETWEEN 1 AND 36),                -- emergency fund: this many months of essential spending
  auto_amount INTEGER, auto_schedule_id INTEGER REFERENCES schedule(id) ON DELETE SET NULL,  -- NULL = on the first day of each month
  auto_from TEXT, round_to INTEGER, round_from TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','used','archived')),
  used_tx_id INTEGER REFERENCES tx(id) ON DELETE SET NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE INDEX goal_user ON goal(user_id);
CREATE TABLE goal_entry (                                        -- + set aside, − taken out. The money itself stays in the account.
  id INTEGER PRIMARY KEY, goal_id INTEGER NOT NULL REFERENCES goal(id) ON DELETE CASCADE, date TEXT NOT NULL, amount INTEGER NOT NULL,
  source TEXT,                                                   -- automatic ones: 'occ:12', 'month:2026-03', 'round:2026-03-02' (never twice)
  tx_id INTEGER REFERENCES tx(id) ON DELETE CASCADE, UNIQUE (goal_id, source));
CREATE INDEX goal_entry_tx ON goal_entry(tx_id);
CREATE TABLE wish (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, name TEXT NOT NULL, amount INTEGER NOT NULL,
  url TEXT NOT NULL DEFAULT '', ask_on TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting','goal','dropped')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE INDEX wish_user ON wish(user_id);
CREATE TABLE insight_seen (
  user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE, key TEXT NOT NULL, PRIMARY KEY (user_id, key));
