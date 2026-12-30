# AI Content Creator

AI Agent yang melihat gambar atau video tanpa suara, membagi adegan, menulis naskah, membuat voice over, lalu merakit video 9:16 atau 16:9.

| Folder | Isi |
|---|---|
| `streamlit_app.py`, `core/` | Aplikasi utama (GitHub + Streamlit) |
| `apps_script/` | Versi ringan untuk Google Apps Script |
| `google_flow/` | Panduan memakai prompt adegan di Google Flow |

## Persiapan: Gemini API key
Buat kunci di https://aistudio.google.com/apikey. Biaya mengikuti tarif Gemini API: https://ai.google.dev/gemini-api/docs/pricing

## A. GitHub + Streamlit Cloud
1. Buat repositori di GitHub, lalu unggah seluruh isi folder ini.
2. Buka https://share.streamlit.io, pilih **Create app**, pilih repositori, isi *Main file path* dengan `streamlit_app.py`.
3. Di **Advanced settings > Secrets**, tempel:
   ```toml
   GEMINI_API_KEY = "kunci-anda"
   APP_PASSWORD = "kata-sandi-anda"
   ```
4. Klik **Deploy**. `packages.txt` memasang ffmpeg dan font secara otomatis.

Tanpa `APP_PASSWORD`, siapa pun yang punya tautan dapat memakai kuota Anda. Jangan pernah menaruh kunci asli di GitHub.

**Menjalankan di komputer sendiri** (perlu Python 3.10+ dan ffmpeg):
```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

## B. Google Apps Script
1. Buka https://script.google.com, buat **New project**.
2. Di **Project Settings**, centang *Show "appsscript.json" manifest file in editor*.
3. Salin isi `Code.gs`, `Index.html` (buat file HTML bernama `Index`), dan `appsscript.json`.
4. Di **Project Settings > Script Properties**, tambahkan `GEMINI_API_KEY`.
5. **Deploy > New deployment > Web app**, akses **Only myself**, lalu buka URL-nya di Chrome atau Edge.

Apps Script tidak bisa menjalankan ffmpeg, jadi video direkam oleh browser sesuai durasinya. Tab harus tetap terbuka di depan. Versi ini hanya 720p, tanpa musik latar dan tanpa peringkasan naskah otomatis.

## C. Google Flow
Lihat `google_flow/PANDUAN_FLOW.md`.

## Cara suara dicocokkan dengan adegan
1. Panjang naskah dibatasi menurut durasi adegan dan laju bicara bahasa.
2. Suara dibuat per adegan lalu durasinya diukur.
3. Bila terlalu panjang: naskah diringkas (opsional), suara dipercepat sampai 1,15x, klip diperlambat sampai 1,25x, lalu gambar terakhir ditahan.
4. Adegan dari gambar selalu mengikuti panjang suara.

## Mengubah pilihan
Bahasa, suara, tone, jenis konten, dan nama model ada di `core/options.py` (Streamlit), serta di awal `Code.gs` dan `Index.html` (Apps Script).
