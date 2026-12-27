# Pacar-AI: pendamping AI pribadi di Telegram

Bot Telegram dengan persona yang bisa diatur, memori jangka panjang (SQLite), balasan singkat ala chat, pengingat, sapa duluan,
nyariin kalau lama tidak membalas, sapaan pagi-siang-malam, selfie/gambar, dan voice note dua arah.
Semuanya dipasang dan dikelola lewat satu berkas: **`opsdeck.py`**.

> Proyek pribadi. Bot hanya melayani satu pemilik (`OWNER_ID`). Teks dan rekaman suara dikirim ke penyedia AI pilihanmu.

---

## 1. Pasang (cukup unduh satu berkas)

**Termux** (pasang Termux dari F-Droid atau GitHub):
```sh
pkg install -y python curl
curl -fsSL -o opsdeck.py https://raw.githubusercontent.com/ShimaYuu205/Pacar-AI/main/opsdeck.py
python opsdeck.py
```

**VPS / STB / Linux:**
```sh
sudo apt-get install -y python3 curl      # tanpa sudo jika sudah root
curl -fsSL -o opsdeck.py https://raw.githubusercontent.com/ShimaYuu205/Pacar-AI/main/opsdeck.py
python3 opsdeck.py
```
Repo private? Unduhan mentah akan gagal. Pakai `git clone` lalu jalankan `python opsdeck.py` dari dalam folder hasil clone.

### Yang dilakukan OpsDeck (pemasang bertahap)

1. **Memilih lokasi.** Ia menampilkan folder tempat kamu berada, lalu menawarkan tempat pasang:
   - Termux: rumah Termux `~/Pacar-AI` (disarankan), atau penyimpanan HP (folder Download). Kalau perlu izin penyimpanan, OpsDeck menjalankan `termux-setup-storage` untukmu.
   - VPS/STB: folder baru, misalnya `~/Pacar-AI` atau `/opt/pacar-ai`.
2. **Memasang kebutuhan terminal:** `git`, `tmux`, `ffmpeg`, dan (Linux) `python3-venv`. Hanya yang belum ada.
3. **Mengunduh bot** dari GitHub ke folder tujuan. Kamu bisa memilih **versi terbaru**, **rilis bertanda** (mis. `1.0`), atau **salinan lama** dari folder `AI-GF/backup/`.
4. **Memasang paket Python** (di Termux langsung, di Linux lewat venv).
5. **Mengisi `.env` satu per satu.** `.env` dibuat ulang dari `.env.example` (kalau sudah ada, yang lama diganti nama, tidak dihapus). OpsDeck menanyakan satu per satu dan menunjukkan **tempat mengambilnya**:
   - Token bot Telegram: **@BotFather** (https://t.me/BotFather)
   - ID Telegram-mu: **@userinfobot** (https://t.me/userinfobot)
   - Kunci Gemini: **https://aistudio.google.com/api-keys**
   Token dan kunci ditempel lewat input tersembunyi. Setelah kunci Gemini diberikan, OpsDeck **menguji beberapa model** dan menampilkan yang merespons dengan baik. Kamu memilih dengan angka, **boleh banyak** (yang pertama jadi model utama, sisanya cadangan).
6. **Memasang perintah `opsdeck`, menyalakan bot,** dan (Termux) menawarkan auto-start setelah HP restart.

Kalau sudah pernah dipasang, OpsDeck mengenalinya dari `.env` dan kondisi bot: pemasangan tidak diulang. Kamu bisa langsung membuka menu, atau hanya memperbarui tools (`opsdeck self-update`).
Kalau pemasangan terhenti di tengah, jalankan lagi: langkah yang sudah selesai dilewati.

---

## 2. Setelah terpasang

Ketik `opsdeck` untuk membuka menu:

| Menu | Fungsi |
|---|---|
| 1-4 | Status perangkat, jaringan, kesehatan bot, dasbor langsung |
| 5 | Kontrol bot: mulai, hentikan, restart, lihat log (tmux) |
| 6 | Aktifkan atau matikan fitur (sapa duluan, nyariin, sapaan, suara, gambar) |
| 7 | Ubah pengaturan dan kunci rahasia |
| 8 | Cadangan `memori.db` dengan verifikasi dan rotasi |
| 9 | Update dari GitHub (`git pull --ff-only`) dan info rilis terbaru |
| 10 | Cek STB lewat SSH |
| 11 | Pindai rahasia dan berkas pribadi sebelum upload |
| 12-13 | Laporan Markdown, info dan bantuan |
| 14 | Pemasangan: setup atau lanjutkan pengisian |
| 15 | Update OpsDeck (tools) |
| 16 | Rapikan folder ke tata letak `AI-GF/` |
| 17 | Simpan versi bot ke `backup/` |

Nomor menu bisa dipakai langsung: `opsdeck 11` sama dengan `opsdeck scan`. Perintah lain: `opsdeck start | stop | restart | boot | status | net | bot | backup | update --pull | report | watch | stb HOST`.
Kode keluar 0/1/2 (sehat/peringatan/gagal) dan `--json` tersedia untuk otomatisasi. Perubahan `.env` baru berlaku setelah restart bot.

---

## 3. Struktur repo

```
Pacar-AI/
├── README.md
├── .gitignore
├── opsdeck.py              satu-satunya berkas yang perlu diunduh pengguna
└── AI-GF/
    ├── bot.py              bot versi terbaru
    ├── persona.example.txt contoh persona (jadi persona.txt saat dipasang)
    ├── .env.example        contoh konfigurasi
    ├── requirements.txt
    ├── backup/             riwayat versi: v1.0/, v1.1/, ... + CHANGELOG.md
    └── tools/              skrip Python tambahan (skrip pembaruan bertahap)
```
Berkas pribadi (`.env`, `memori.db`, `luna.log`, `persona.txt`, cadangan lokal) berada di folder yang sama saat dipakai, tetapi **tidak pernah ikut ke GitHub** (`.gitignore` + `opsdeck scan`).

## 4. Versi

- **Terbaru:** cabang `main`. Update lewat menu 9 atau `opsdeck update --pull`.
- **Rilis bertanda:** `1.0`, `1.1`, ... di halaman **Releases**. Pilih saat pemasangan, atau `git fetch --tags && git checkout 1.0` (kembali: `git checkout main`).
- **Salinan lama:** folder `AI-GF/backup/vX.Y/` berisi `bot.py` pada versi itu dan catatan perubahannya. Ditawarkan saat pemasangan, jadi pengguna bisa mencoba versi lama maupun terbaru.

## 5. Mengisi `.env` manual (opsional)

Biasanya cukup lewat pemasang atau menu 7. Kalau mau edit sendiri: `nano AI-GF/.env` (Termux: Ctrl+O simpan, Ctrl+X keluar). Satu pengaturan per baris `NAMA=nilai`, tanpa spasi di sekitar `=` dan tanpa tanda kutip. Daftar lengkap beserta komentar ada di `AI-GF/.env.example`.

Isian wajib: `TELEGRAM_TOKEN`, `OWNER_ID`, `PROVIDER`, `API_KEY`, `MODEL`. Periksa dengan `opsdeck bot`.
Error 401: kunci salah. 404: nama model tidak ada. 429: jatah gratis harian model itu habis (tambah model cadangan). 503: model sibuk, bot mencoba ulang sendiri.

## 6. Keamanan dan privasi

- **Jangan pernah** meng-commit `.env`, `memori.db` (berisi riwayat chat), atau `luna.log`.
- Sebelum commit: `opsdeck scan`. Pasang penjaga otomatis: `opsdeck scan --hook` (commit yang memuat rahasia ditolak).
- Token atau kunci yang pernah terlihat di screenshot, repo, atau chat: anggap bocor. Ganti token lewat `/revoke` di @BotFather dan buat kunci baru di dashboard penyedia.
- Disarankan repo **private** kalau persona dan pengaturanmu bersifat pribadi.

## 7. Untuk pemilik repo

- **Merapikan folder lama** (berkas datar, banyak `.bak`): `opsdeck rapikan`. Berkas hanya dipindah, tidak ada yang dihapus: berkas bot ke `AI-GF/`, salinan lama ke `AI-GF/backup/arsip-lokal/`, skrip tambahan ke `AI-GF/tools/`.
- **Menyimpan versi:** `opsdeck snapshot 1.2 --note "ringkasan perubahan"` membuat `AI-GF/backup/v1.2/` dan menambah `CHANGELOG.md`.
- **Merilis:** `opsdeck scan`, `git add -A`, `git commit`, `git tag -a 1.2 -m "ringkasan"`, `git push origin main --tags`, lalu di GitHub buka **Releases**, **Draft a new release**, pilih tag `1.2`.

Tambahkan berkas `LICENSE` sesuai keinginanmu sebelum repo dibuat publik.
