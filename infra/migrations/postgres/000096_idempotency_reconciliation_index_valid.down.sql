-- 000096 guards the reconciliation due index and changes no state. The
-- rollback for this pair is 000095's down, which drops the index; a one-step
-- rollback to 95 keeps the index that 000095 built, and reapplying 96 leaves
-- the schema intact.
SELECT 1;
