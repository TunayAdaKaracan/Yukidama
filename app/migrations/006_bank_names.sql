-- How the bank writes a repeating payment ("fondazione camplus" for Rent): rows of bank files with that name pay it.
ALTER TABLE schedule ADD COLUMN bank_name TEXT NOT NULL DEFAULT '';
