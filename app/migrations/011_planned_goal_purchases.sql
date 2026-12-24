-- Buying what a goal saved for is paid with money set aside earlier: a planned payment, not everyday spending.
UPDATE tx SET planned = 1 WHERE kind = 'expense' AND id IN (SELECT used_tx_id FROM goal WHERE used_tx_id IS NOT NULL);
UPDATE tx SET planned = 1 WHERE kind = 'expense' AND id IN (SELECT tx_id FROM goal_entry WHERE amount < 0 AND tx_id IS NOT NULL);
