-- A payment row a bank file made for a payment from before its plan (history): it only holds that payment, and goes
-- when the payment does, instead of becoming a bill nobody asked for. Rows made so far: before the plan's first date,
-- paid by an imported transaction.
ALTER TABLE occurrence ADD COLUMN history INTEGER NOT NULL DEFAULT 0;
UPDATE occurrence SET history = 1 WHERE original_due < (SELECT s.from_date FROM schedule s WHERE s.id = occurrence.schedule_id AND s.kind != 'card')
  AND EXISTS (SELECT 1 FROM tx t WHERE t.occurrence_id = occurrence.id AND t.import_id IS NOT NULL);
-- and the ones whose transaction already went (import undone, row trashed): not owed
UPDATE occurrence SET status = 'skipped' WHERE history = 1 AND status = 'due'
  AND NOT EXISTS (SELECT 1 FROM tx t WHERE t.occurrence_id = occurrence.id AND t.deleted_at IS NULL);
