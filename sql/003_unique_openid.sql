-- Run once on an existing database. Identical non-null IDs must be reviewed first.
-- No accounts or histories are removed or combined by this migration.
ALTER TABLE users
    MODIFY openid VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL,
    ADD UNIQUE KEY uq_users_openid (openid);
