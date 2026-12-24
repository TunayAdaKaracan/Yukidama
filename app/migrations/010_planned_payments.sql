-- "this pays something planned": a ticked bill, an installment, one paid off early. It isn't everyday spending, and it stays
-- that way when the repeating payment it belonged to is deleted (its link to the due payment goes then).
ALTER TABLE tx ADD COLUMN planned INTEGER NOT NULL DEFAULT 0;
UPDATE tx SET planned = 1 WHERE occurrence_id IS NOT NULL;
-- installments paid off early or given back, before this existed
UPDATE tx SET planned = 1 WHERE kind = 'expense' AND note IN ('paid off early', 'given back') AND payee_id IN
  (SELECT p.id FROM payee p JOIN schedule s ON s.user_id = p.user_id AND s.name = p.name AND s.kind IN ('installment', 'loan'));
