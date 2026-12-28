# Panduan Deploy Qurio (Vercel + Supabase)

Hasil akhirnya: Qurio bisa dibuka di `https://nama-proyek.vercel.app`. Yang dibutuhkan: akun GitHub, [Supabase](https://supabase.com), [OpenRouter](https://openrouter.ai), dan [Vercel](https://vercel.com).

> Jangan pernah menaruh kunci rahasia di repo atau chat. Isi hanya di halaman *Environment Variables* Vercel.

## 1. Supabase

1. Buat proyek baru. Pilih region **Southeast Asia (Singapore)** dan simpan kata sandi database-nya.
2. Buka **SQL Editor**, tempel seluruh isi [`migrations/schema_postgres.sql`](../migrations/schema_postgres.sql), lalu **Run**.
3. Ulangi untuk [`migrations/supabase_storage.sql`](../migrations/supabase_storage.sql).
4. Catat nilai berikut:

| Nilai | Lokasi |
|---|---|
| Project URL | Settings → API |
| Kunci publik (`anon` / *publishable*) | Settings → API Keys |
| Kunci rahasia (`service_role` / *secret*) | Settings → API Keys |
| Connection string **Transaction pooler** (port `6543`) | tombol **Connect** |

Ganti `[YOUR-PASSWORD]` pada connection string dengan kata sandi database. Jika kata sandi berisi simbol seperti `@`, `#`, atau `/`, simbol itu harus di-*encode* (`@` menjadi `%40`). Lebih mudah memakai kata sandi huruf dan angka saja.

## 2. OpenRouter

Buat API key di **Keys**. Akun tanpa kredit dibatasi sekitar 50 permintaan per hari untuk seluruh pengguna situs.

| Pilihan `EMBEDDING_MODEL` | Kapan dipakai |
|---|---|
| *(dikosongkan)* | Gratis sepenuhnya. Pencarian materi memakai kata kunci dan tidak mengurangi jatah harian |
| `openai/text-embedding-3-small` | Jika akun punya kredit. Pencarian memahami makna, bukan hanya kata yang sama |

Setelah mengganti model, unggah ulang materi lama, karena vektor dari model berbeda tidak bisa dibandingkan.

## 3. Vercel

1. **Add New → Project**, lalu impor repo ini. Pengaturan build sudah ada di `vercel.json`.
2. Sebelum **Deploy**, isi **Environment Variables**:

| Nama | Isi |
|---|---|
| `DATABASE_URL` | Connection string transaction pooler |
| `SUPABASE_URL` | Project URL |
| `SUPABASE_ANON_KEY` | Kunci publik |
| `SUPABASE_SERVICE_ROLE_KEY` | Kunci rahasia |
| `VITE_SUPABASE_URL` | Sama dengan `SUPABASE_URL` |
| `VITE_SUPABASE_ANON_KEY` | Sama dengan `SUPABASE_ANON_KEY` |
| `OPENROUTER_API_KEY` | API key OpenRouter |
| `OPENROUTER_MODEL` | `openrouter/free` |
| `EMBEDDING_MODEL` | Lihat tabel di atas |

Kunci rahasia **tidak boleh** diberi awalan `VITE_`, karena semua variabel `VITE_` terlihat oleh publik.

3. Di **Settings → Functions**, pilih region **Singapore (sin1)** agar dekat dengan database.
4. Setelah mengubah variabel, lakukan **Redeploy**.

## 4. Alamat login di Supabase

Buka **Authentication → URL Configuration**, isi **Site URL** dengan alamat Vercel Anda, dan tambahkan alamat yang sama ke **Redirect URLs**.

- **Login email:** layanan email bawaan Supabase sangat terbatas. Untuk demo, matikan **Confirm email** di pengaturan penyedia Email agar pendaftar langsung bisa masuk.
- **Login Google (opsional):** aktifkan penyedia Google di Supabase dan isi kredensial OAuth dari Google Cloud. Sebelum itu, tombol Google akan gagal.

## 5. Periksa

1. Buka `https://nama-proyek.vercel.app/api/health?check=1`. Bagian `checks` memeriksa konfigurasi, database, login, dan penyimpanan; semuanya harus `ok`. Jika tidak, pesannya menyebut variabel yang perlu diperbaiki (tanpa menampilkan isinya).
   Halaman itu juga menampilkan `"status":"healthy"` dan `"environment":"production"`.
2. Daftar, unggah PDF, buka halamannya, ajukan pertanyaan, buat ringkasan dan kuis.
3. Muat ulang halaman: dokumen harus tetap ada.

| Gejala | Penyebab umum |
|---|---|
| "Backend gagal menyala" atau "Database sedang bermasalah" | Buka `/api/health?check=1` dan ikuti pesannya; biasanya `DATABASE_URL` |
| "Autentikasi diperlukan" setelah login | `SUPABASE_*` berbeda dengan `VITE_SUPABASE_*`, atau belum redeploy |
| "Penyimpanan berkas sedang bermasalah" | `supabase_storage.sql` belum dijalankan, atau kunci rahasia salah |
| "Layanan AI sedang tidak tersedia" | Jatah harian OpenRouter habis atau API key salah |
| Semua gagal setelah lama tidak dipakai | Proyek Supabase dijeda; buka dashboard lalu **Restore** |

**Sebelum demo:** buka situsnya sehari sebelumnya. Proyek Supabase gratis dijeda setelah 7 hari tanpa aktivitas.

## 6. Domain sendiri (opsional)

Ganti nama proyek di Vercel untuk mendapat alamat yang lebih rapi. Untuk domain gratis seperti `is-a.dev`, daftarkan sesuai aturannya, tambahkan di **Settings → Domains**, lalu perbarui alamat login pada langkah 4.
