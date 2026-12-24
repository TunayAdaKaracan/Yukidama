-- Indexes that hold every column a frequent question needs, so it's answered from the index alone, without reading the
-- transactions themselves. Each one starts with the same columns as the one it replaces, so it does that one's work too.
-- balances (wallets.BALANCE)
CREATE INDEX tx_out ON tx(account_id, date, deleted_at, kind, amount, from_amount);
CREATE INDEX tx_in ON tx(to_account_id, date, deleted_at, kind, to_amount);
DROP INDEX tx_account;
DROP INDEX tx_to_account;
-- the names you've used and the "make it a rule?" suggestions (categories.payees, rules.offers)
CREATE INDEX tx_payee_last ON tx(payee_id, deleted_at, kind, date);
DROP INDEX tx_payee;
CREATE INDEX tx_user_payee ON tx(user_id, deleted_at, payee_id);
CREATE INDEX split_tx_category ON tx_split(tx_id, category_id);
DROP INDEX split_tx;
ANALYZE;
