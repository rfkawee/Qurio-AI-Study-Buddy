# Rancangan: deploy Qurio ke Vercel + Supabase

Status: disetujui 2026-12-28

## Tujuan
Qurio bisa dibuka siapa pun lewat tautan publik, tanpa biaya hosting atau domain. Dugaan pemakaian: demo skripsi (belum dikonfirmasi).

**Bukan tujuan:** melayani trafik besar, pemakaian komersial, fitur belajar baru.
**Dianggap gagal jika:** dokumen pengguna bocor, PDF hilang setelah beberapa waktu, atau jawaban palsu tampil seolah berasal dari materi.

## Pendekatan
| Pilihan | Pertimbangan | Hasil |
|---|---|---|
| Vercel + Supabase | Siap dalam hitungan detik setelah sepi; unggahan lewat backend maksimal 4,5 MB dan tidak ada disk tetap | **Dipilih pengguna** |
| Render + Supabase | Perubahan kode lebih sedikit; bangun sekitar 1 menit setelah 15 menit sepi | Tidak dipilih |
| Netlify | Tidak menjalankan Python | Gugur |

## Susunan
- **Vercel, satu proyek:** hasil build Vite disajikan statis; `api/index.py` mengekspor `app` FastAPI untuk `/api/*`. Durasi maksimal fungsi 300 detik.
- **Supabase:** Postgres + pgvector, Auth, dan Storage (bucket privat `documents`, maksimal 5 MB per berkas).
- **OpenRouter:** chat, ringkasan, kuis, dan embedding.
- **Domain:** `*.vercel.app`. Domain `is-a.dev` dapat menyusul tanpa perubahan kode.

## Perubahan
### 1. Unggah dan baca berkas
1. Browser meminta tautan unggah. Backend memeriksa login, ekstensi, dan ukuran, lalu membuat signed URL untuk `{member_id}/{document_id}{ext}`.
2. Browser mengirim berkas langsung ke Supabase Storage.
3. Browser meminta pemrosesan. Backend mengunduh berkas, memeriksa ulang ukuran sebenarnya, lalu mengekstrak dan mengindeks. Jika gagal, berkas dan data parsial dihapus.

Isi per halaman pindah dari `uploads/*_content.json` ke tabel `document_contents`. PDF dibaca lewat endpoint yang ada sekarang dengan respons streaming, sehingga cek kepemilikan tetap berlaku. Menghapus dokumen juga menghapus berkasnya di Storage.

Mode lokal tanpa Supabase tetap memakai folder `uploads/` dan endpoint unggah lama.

### 2. Database
- Memakai transaction pooler Supabase (port 6543) dengan `NullPool`.
- Skema Postgres dibuat sekali lewat `migrations/schema_postgres.sql`, bukan setiap kali server menyala. SQLite lokal tetap dibuat otomatis.
- RLS aktif di semua tabel tanpa policy, dan hak `anon` serta `authenticated` dicabut. Browser tidak mengakses tabel langsung; semua lewat backend.

### 3. Pencarian materi
- Model diatur lewat `EMBEDDING_MODEL`, bukan ditulis tetap di kode, karena ketersediaan model gratis berubah-ubah.
- Embedding dikirim per kelompok, bukan satu permintaan per potongan teks.
- Kolom tetap 768 dimensi. Vektor yang lebih panjang dipotong dan dinormalisasi ulang **hanya jika** uji dengan API key asli menunjukkan hasil pencarian tetap baik.
- Vektor hash palsu dihapus. Jika embedding tidak tersedia, pencarian memakai kecocokan kata kunci dan kejadiannya dicatat di log.

### 4. Perilaku di production
- **Wajib login.** Akses tamu ditolak dengan 401 di production, karena akun tamu dipakai bersama: dokumennya saling terlihat dan jatah AI bisa dihabiskan siapa saja.
- **Tidak ada jawaban palsu.** Jika AI gagal atau jatah habis, pengguna melihat pesan yang jelas, bukan kuis atau ringkasan generik. Teks contoh hanya tersisa di development tanpa API key.
- Percobaan ulang otomatis ke OpenRouter dimatikan, karena permintaan gagal ikut menghabiskan jatah harian.

### 5. Konfigurasi dan panduan
- `vercel.json`, `api/index.py`, dan pembaruan `.env.example`.
- `docs/DEPLOY.md` berbahasa Indonesia: membuat proyek Supabase, menjalankan SQL, membuat bucket, mengisi environment variable, menghubungkan repo ke Vercel, dan mengatur alamat login di Supabase.

Berkas Docker tidak diubah.

## Pengujian
- Tes otomatis ditulis lebih dulu untuk alur unggah, cek kepemilikan berkas, penolakan tamu, pencarian kata kunci, dan kegagalan AI.
- SQL dan pencarian vektor diuji pada Postgres + pgvector sungguhan bila dapat dipasang di lingkungan kerja.
- Typecheck, build, dan uji browser dengan Supabase tiruan.
- **Hanya bisa diuji setelah pengguna membuat akun:** rute `/api/*` di Vercel, Storage asli, login asli, dan kualitas embedding.

## Batas yang diterima
- OpenRouter gratis: 50 permintaan per hari untuk seluruh pengguna; 1.000 setelah membeli kredit $10.
- Supabase gratis dijeda setelah 7 hari tanpa aktivitas.
- Transkrip YouTube mungkin diblokir untuk server cloud; berkas tetap bisa dipakai.
- Vercel gratis hanya untuk pemakaian nonkomersial.

## Urutan
Dikerjakan di branch `claude/deploy-vercel`, di atas PR #1. PR #1 di-merge lebih dulu, lalu deploy percobaan, baru dibuka untuk umum.
