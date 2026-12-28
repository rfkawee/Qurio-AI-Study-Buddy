# Deploy Vercel + Supabase: rencana kerja

**Tujuan:** Qurio berjalan di Vercel (statis + fungsi FastAPI) dengan Supabase untuk Postgres, Auth, dan Storage.
**Spec:** `docs/superpowers/specs/2026-12-28-deploy-vercel-design.md`
**Eksekusi:** langsung di sesi ini, tes lebih dulu.

## Batasan
- Bundle fungsi Python maksimal 225 MB (diukur lewat `vercel build`), berkas maksimal 5 MB, body lewat fungsi maksimal 4,5 MB.
- Mode lokal (SQLite, folder `uploads/`, tanpa Supabase) dan Docker tetap jalan.
- Kode status mengikuti AGENTS.md: 400, 401, 404, 413, 500.

## Perubahan kecil terhadap spec
- `create_all` hanya dilewati di Vercel (`AUTO_INIT_DB`), bukan di semua Postgres, supaya Docker tidak rusak.
- `numpy` dilepas dan diganti `math` bawaan agar bundle muat.

## Tugas
- [x] **1. Konfigurasi & bundle:** `requirements.txt` / `requirements-dev.txt`, `vercel.json`, `api/index.py`, `.python-version`, `app/config.py`, `app/database.py`
  - `RewrittenPathMiddleware`: `/api/index?__path=health` diarahkan ke `/api/health`; path asli tidak diubah.
- [x] **2. Penyimpanan & ingestion:** `app/core/storage.py` (`create_upload`, `download`, `delete`), `app/core/ingestion.py` (`index_document`), tabel `document_contents`, endpoint `POST /api/documents/upload-url` dan `POST /api/documents/process`
- [x] **3. Pencarian:** `app/core/embeddings.py` (`embed_texts -> Optional[List[List[float]]]`), `app/core/rag.py` (vektor, lalu kata kunci)
- [x] **4. Perilaku production:** tamu ditolak 401; `AIUnavailableError` menggantikan teks contoh
- [x] **5. SQL:** RLS dan pencabutan hak `anon`/`authenticated`; `migrations/supabase_storage.sql`
- [x] **6. Frontend:** alur unggah baru, pesan error chat, wajib login di build production
- [x] **7. `docs/DEPLOY.md`**, README, `.env.example`

## Fokus tinjauan
1. PDF berisi karakter NUL: Postgres menolaknya, harus dibersihkan sebelum disimpan.
2. Berkas di Storage lebih besar dari ukuran yang dilaporkan browser: ditolak 413 dan dihapus.
3. Pengguna lain memproses `document_id` yang bukan miliknya: 404.
4. Aliran chat putus di tengah: tampil sebagai error, tidak disambung jawaban model lain.
5. Nama berkas non-ASCII: PDF tetap bisa dibuka.
