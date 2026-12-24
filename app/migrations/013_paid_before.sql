-- An installment plan or loan added partway through: what the payments before it came to (they can differ from the
-- later ones by a cent, so they can't be worked out afterwards). Plans made before this stay NULL: guessed as before.
ALTER TABLE schedule ADD COLUMN paid_before INTEGER;
