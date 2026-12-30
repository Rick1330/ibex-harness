-- 000092 guards the cleanup backlog index and changes no state. The rollback
-- for this pair is 000091's down, which drops the index; a one-step rollback
-- to 91 keeps the index that 000091 built, and reapplying 92 leaves the schema
-- intact.
SELECT 1;
