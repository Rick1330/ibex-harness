-- 000086 guards the retention index and changes no state. The rollback for
-- this pair is 000085's down, which drops the index; a one-step rollback to 85
-- keeps the index that 000085 built, and reapplying 86 leaves the schema intact.
SELECT 1;
