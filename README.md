# Pacar-AI: pendamping AI pribadi di Telegram + OpsDeck

Bot Telegram dengan persona yang bisa diatur (`persona.txt`), memori jangka panjang (SQLite), balasan singkat ala chat,
pengingat, sapa duluan, nyariin kalau lama tidak membalas, sapaan pagi-siang-malam, selfie/gambar, dan voice note dua arah.
Dilengkapi **OpsDeck**, toolkit terminal dengan menu untuk mengelola bot dari Termux atau Linux.

> Proyek pribadi. Bot hanya melayani satu pemilik (`OWNER_ID`). Teks dan rekaman suara dikirim ke penyedia AI yang kamu pilih.

Rilis terbaru: lihat halaman **Releases** di GitHub (tag `1.0`, `1.1`, dan seterusnya).

---

## 1. Instalasi

### Langkah 0: siapkan tiga hal ini dulu

| Yang dibutuhkan | Cara mendapatkan |
|---|---|
| **Token bot Telegram** | Di Telegram, chat **@BotFather**, kirim `/newbot`, ikuti pertanyaannya, lalu salin token yang diberikan. Bentuknya `123456789:AAExxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx`. |
| **ID Telegram-mu** | Chat bot pencari ID seperti **@userinfobot**, lalu salin angka ID-nya. Hanya ID ini yang boleh mengobrol dengan bot. |
| **Kunci API AI** | Gemini: aistudio.google.com, menu *API keys* (ada jatah gratis). Groq: console.groq.com, menu *API Keys*. Claude: console.anthropic.com (saldo prabayar). |

### Langkah 1: pasang kodenya (pilih salah satu)

**A. Clone (disarankan, karena bisa di-update lewat OpsDeck):**
```sh
git clone https://github.com/ShimaYuu205/Pacar-AI.git luna
cd luna
```
Repo private? Saat diminta password, pakai Personal Access Token GitHub, bukan password akun.

**B. Unduh rilis tertentu:** buka **Releases**, pilih versi (misalnya `1.0`), unduh **Source code (zip)**, ekstrak, lalu masuk ke foldernya.
Catatan: zip rilis bukan repo git, jadi menu **Update** di OpsDeck tidak bisa dipakai. Untuk pindah versi dengan clone: `git fetch --tags && git checkout 1.0`.

### Langkah 2: jalankan pemasang
```sh
sh install.sh
```
Pemasang menginstal dependensi, membuat `.env` dan `persona.txt` dari contoh, dan memasang perintah `opsdeck`.
- **Termux** (pasang dari F-Droid atau GitHub): otomatis memasang `python git tmux ffmpeg`.
- **Linux/STB**: siapkan dulu `python3 python3-venv git tmux` (ffmpeg opsional).

### Langkah 3: isi `.env`
Lihat bagian **2. Mengisi .env** di bawah.

### Langkah 4: nyalakan
```sh
opsdeck
```
Pilih **5 Kontrol bot**, lalu **1 Mulai bot**. Kirim pesan ke bot di Telegram. Ketik `/status` untuk melihat penyedia AI dan fitur yang aktif.

---

## 2. Mengisi `.env`

`.env` berisi pengaturan dan rahasia bot. File ini dibuat otomatis dari `.env.example` oleh `install.sh` dan **tidak pernah di-commit**.

### Cara A (disarankan): lewat menu OpsDeck
`opsdeck`, lalu pilih **7 Pengaturan & kunci**.
- Token Telegram dan kunci API dimasukkan dengan **input tersembunyi** (tidak tampil di layar, tidak ada di riwayat terminal).
- Nilainya divalidasi: token yang salah format langsung ditolak.
- Setelah selesai, menu menawarkan restart bot agar perubahan berlaku.

### Cara B: edit manual
```sh
nano .env
```
Di Termux: **Ctrl+O**, Enter untuk menyimpan, **Ctrl+X** untuk keluar. Aturan penulisan:
- Satu pengaturan per baris, bentuknya `NAMA=nilai`.
- **Tanpa spasi** di sekitar `=`, **tanpa tanda kutip**.
- Baris yang diawali `#` diabaikan (komentar).

### Isian wajib

| Kunci | Isi | Contoh bentuk |
|---|---|---|
| `TELEGRAM_TOKEN` | Token dari @BotFather | `123456789:AAExxxx...` |
| `OWNER_ID` | ID Telegram-mu (angka) | `123456789` |
| `PROVIDER` | Penyedia AI: `gemini`, `anthropic`, atau `openai` (untuk Groq/OpenRouter/Ollama, isi juga `BASE_URL`) | `gemini` |
| `API_KEY` | Kunci dari penyedia di atas | `AQ.xxxx...` |
| `MODEL` | Nama model dari dashboard penyedia | `gemini-flash-latest` |

Contoh minimal:
```
TELEGRAM_TOKEN=123456789:AAExxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
OWNER_ID=123456789
PROVIDER=gemini
API_KEY=isi_kunci_api_kamu
MODEL=gemini-flash-latest
```

### Isian yang sering diubah

| Kunci | Fungsi | Bawaan |
|---|---|---|
| `NAMA_AI`, `PANGGILAN` | Nama bot dan cara ia menyebutmu | `Luna`, `kamu` |
| `FALLBACK_MODELS` | Model cadangan (pisah koma) kalau model utama sibuk atau kuotanya habis | kosong |
| `TZ_NAME` | Zona waktu: `Asia/Jakarta`, `Asia/Makassar`, `Asia/Jayapura` | `Asia/Jakarta` |
| `PROACTIVE`, `NYARIIN`, `SAPA_AKTIF` | Nyalakan (`1`) atau matikan (`0`) sapa duluan, nyariin, sapaan rutin | lihat `.env.example` |
| `ACTIVE_FROM`, `ACTIVE_TO`, `NYARIIN_FROM`, `NYARIIN_TO` | Jam aktif pesan otomatis (0-24) | 8 sampai 22/23 |
| `TEMPERATURE` | Kreativitas jawaban (0-2). Disarankan 0.9 sampai 1.2 | `1.0` |
| `IMAGE_PROVIDER` | `pollinations` (gratis), `gemini`, atau `none` | `pollinations` |
| `VOICE_REPLY`, `STT_PROVIDER`, `TTS_PROVIDER` | Voice note: kapan membalas dengan suara, cara mendengar, cara berbicara | `auto`, `gemini`, `edge` |

Daftar lengkap beserta komentar ada di `.env.example`. Sebagian besar bisa diubah lewat menu **6 Fitur** dan **7 Pengaturan**.

### Memeriksa hasilnya
```sh
opsdeck bot
```
Baris **Konfigurasi .env** harus berstatus OK. Kalau ada peringatan:

| Pesan | Artinya |
|---|---|
| format `TELEGRAM_TOKEN` tidak lazim | Token salah salin: ada spasi, tanda kutip, atau terpotong |
| `OWNER_ID` harus angka | Yang diisi bukan ID angka |
| `API_KEY` belum diisi | Kunci kosong |
| `TEMPERATURE` tinggi | Di atas 1.3, jawaban bisa ngawur |

Kalau bot jalan tetapi membalas dengan kode error:
- **401**: kunci API salah atau sudah dihapus.
- **404**: nama `MODEL` tidak ada. Cek nama model terbaru di dashboard penyedia.
- **429**: jatah gratis harian model itu habis. Isi `FALLBACK_MODELS` dengan model lain atau tunggu reset.
- **503**: model sedang sibuk. Bot mencoba ulang dan pindah ke model cadangan sendiri.

Setiap perubahan `.env` baru berlaku setelah **bot di-restart** (OpsDeck, menu 5, Restart).

### Keamanan kunci
- Jangan menempel token atau kunci ke chat, screenshot, atau isu GitHub.
- Kalau pernah terlihat orang lain: token Telegram diganti lewat `/revoke` di @BotFather, kunci API dihapus dan dibuat baru di dashboard penyedia, lalu isi ulang lewat menu 7.

---

## 3. Rilis dan versi

- Setiap versi stabil diberi **tag** (`1.0`, `1.1`, ...) dan dipublikasikan di **Releases**.
- OpsDeck menampilkan versi yang kamu pakai (menu utama baris *Repo*) dan rilis terbaru (menu **9 Update**).
- Mengikuti versi terbaru: tetap di cabang `main`, lalu menu **9 Update** (atau `opsdeck update --pull`).
- Mengunci ke satu rilis: `git fetch --tags && git checkout 1.0`. Kembali mengikuti terbaru: `git checkout main`.
- Setelah update, menu menawarkan restart bot. Kalau `requirements.txt` berubah, menu juga menawarkan memasang paket barunya.

**Untuk pemilik repo, membuat rilis baru:**
```sh
git tag -a 1.1 -m "Ringkasan perubahan"
git push origin 1.1
```
Lalu di GitHub buka **Releases**, **Draft a new release**, pilih tag `1.1`, tulis catatan rilis, dan publikasikan.
Sebelum itu, jalankan `opsdeck scan` agar tidak ada rahasia yang ikut.

---

## 4. OpsDeck

`opsdeck` tanpa argumen membuka menu:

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

Perintah langsung: `opsdeck status | net | bot | backup | update --pull | scan | report | watch | stb HOST`.
Nomor menu juga bisa dipakai langsung sebagai jalan pintas: `opsdeck 11` sama dengan `opsdeck scan`, `opsdeck 7` langsung membuka pengaturan.
Kode keluar 0/1/2 (sehat/peringatan/gagal) dan `--json` tersedia untuk otomatisasi.

## 5. Keamanan dan privasi

- **Jangan pernah** meng-commit `.env`, `memori.db` (berisi riwayat chat), atau `luna.log`. `.gitignore` sudah menolaknya.
- Sebelum commit: `opsdeck scan`. Pasang penjaga otomatis: `opsdeck scan --hook` (commit yang memuat rahasia akan ditolak).
  Contoh palsu di dokumentasi (seperti `xxxxxxxx`) dan baris yang diberi komentar `opsdeck:ignore` tidak dianggap rahasia.
- Disarankan repo **private** kalau persona dan pengaturanmu bersifat pribadi.

## 6. Struktur

```
bot.py               bot Telegram
opsdeck.py           toolkit dan menu
persona.example.txt  contoh persona (salin jadi persona.txt)
.env.example         contoh konfigurasi
install.sh           pemasang cepat
requirements.txt     dependensi Python
```

Tambahkan berkas `LICENSE` sesuai keinginanmu sebelum repo dibuat publik.
