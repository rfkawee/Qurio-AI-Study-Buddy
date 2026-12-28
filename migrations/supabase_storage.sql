-- Bucket privat untuk berkas materi. Jalankan sekali di SQL Editor Supabase setelah schema_postgres.sql.
-- Tidak ada policy: browser hanya dapat mengunggah memakai token sekali pakai yang dibuat backend.
INSERT INTO storage.buckets (id, name, public, file_size_limit)
VALUES ('documents', 'documents', FALSE, 5242880)
ON CONFLICT (id) DO UPDATE SET public = FALSE, file_size_limit = EXCLUDED.file_size_limit;
