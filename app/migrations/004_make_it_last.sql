-- Money that has to last until a date, what an account is for, and pockets that are really inside another account.
ALTER TABLE account ADD COLUMN purpose TEXT NOT NULL DEFAULT 'living' CHECK (purpose IN ('living','own'));
ALTER TABLE account ADD COLUMN part_of INTEGER REFERENCES account(id) ON DELETE SET NULL;
CREATE TABLE stretch (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL UNIQUE REFERENCES user(id) ON DELETE CASCADE,
  name TEXT NOT NULL DEFAULT '',                                 -- what comes then: "scholarship"
  until_on TEXT NOT NULL,                                        -- the day it should come
  late_weeks INTEGER NOT NULL DEFAULT 0 CHECK (late_weeks BETWEEN 0 AND 26),
  pace TEXT NOT NULL DEFAULT 'amount' CHECK (pace IN ('amount','budgets','usual')),
  monthly INTEGER);                                              -- everyday living in a month, payments that repeat not included
