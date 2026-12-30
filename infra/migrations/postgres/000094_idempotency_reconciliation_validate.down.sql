-- A validated constraint cannot be un-validated; 000093's down migration
-- drops the constraints (and columns) that 000094 validated. 000093 down
-- replaces the schema with the pre-000093 shape.
SELECT 1;
