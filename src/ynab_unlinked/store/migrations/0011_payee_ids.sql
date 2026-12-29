-- Schema 11: the payee id of every transaction and split line. Renaming a payee changes no
-- transaction for YNAB, so no delta brings the new name: a sync finds the rows to rename by
-- this id. The sync state goes, so the next sync is a full one and fills the new columns.
ALTER TABLE transactions ADD COLUMN payee_id TEXT;
ALTER TABLE subtransactions ADD COLUMN payee_id TEXT;
DELETE FROM sync_state;
