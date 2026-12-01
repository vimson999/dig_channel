-- Run as the owner of public.publication_task_bilibili_uploads (postgres/admin).
-- The application role cappa_rw has DML privileges but cannot ALTER this table.
-- After this transaction succeeds, stamp Alembic revision
-- 20261201_bilibili_limited_free with the application's configured DATABASE_URL.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '60s';

ALTER TABLE public.publication_task_bilibili_uploads
    ADD COLUMN IF NOT EXISTS limited_free_enabled boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS limited_free_start_time bigint,
    ADD COLUMN IF NOT EXISTS limited_free_end_time bigint;

DO $check$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'publication_task_bilibili_uploads'
          AND column_name = 'limited_free_enabled'
          AND data_type = 'boolean'
          AND is_nullable = 'NO'
    ) OR NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'publication_task_bilibili_uploads'
          AND column_name = 'limited_free_start_time'
          AND data_type = 'bigint'
    ) OR NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'publication_task_bilibili_uploads'
          AND column_name = 'limited_free_end_time'
          AND data_type = 'bigint'
    ) THEN
        RAISE EXCEPTION 'Bilibili limited-free columns are incomplete or have unexpected types';
    END IF;
END
$check$;

COMMIT;
