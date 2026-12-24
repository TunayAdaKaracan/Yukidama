-- clearing the bell hides a reminder but remembers it, so something that is still true doesn't ring again
ALTER TABLE notification ADD COLUMN cleared_at TEXT;
