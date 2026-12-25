# Luna: pendamping AI pribadi di Telegram + OpsDeck

Bot Telegram dengan persona yang bisa diatur (`persona.txt`), memori jangka panjang (SQLite), balasan singkat ala chat,
pengingat, sapa duluan, nyariin kalau lama tidak membalas, sapaan pagi-siang-malam, selfie/gambar, dan voice note dua arah.
Dilengkapi **OpsDeck**, toolkit terminal dengan menu untuk mengelola bot dari Termux atau Linux.

> Proyek pribadi. Bot ini hanya melayani satu pemilik (`OWNER_ID`). Rekaman suara dan teks dikirim ke penyedia AI yang kamu pilih.

## Instalasi cepat

```sh
git clone https://github.com/USERNAME/REPO.git luna && cd luna
sh install.sh
opsdeck
```

`install.sh` memasang dependensi, membuat `.env` dan `persona.txt` dari contoh, lalu memasang perintah `opsdeck`.
Di Termux skrip memasang `python git tmux ffmpeg`. Di Linux, siapkan `python3 python3-venv git tmux` lebih dulu.

## Konfigurasi

Jalankan `opsdeck`, pilih **7 Pengaturan & kunci**: token Telegram dan kunci API dimasukkan dengan input tersembunyi
(tidak tampil di layar). Semua opsi ada di `.env.example`. Persona diubah lewat `persona.txt`.

## OpsDeck

`opsdeck` tanpa argumen membuka menu:

| Menu | Fungsi |
|---|---|
| 1-4 | Status perangkat, jaringan, kesehatan bot, dasbor langsung |
| 5 | Kontrol bot: mulai, hentikan, restart, lihat log (tmux) |
| 6 | Aktifkan atau matikan fitur (sapa duluan, nyariin, sapaan, suara, gambar) |
| 7 | Ubah pengaturan dan kunci rahasia |
| 8 | Cadangan `memori.db` dengan verifikasi dan rotasi |
| 9 | Update dari GitHub (`git pull --ff-only`) |
| 10 | Cek STB lewat SSH |
| 11 | Pindai rahasia dan berkas pribadi sebelum upload |
| 12-13 | Laporan Markdown, info dan bantuan |

Perintah langsung: `opsdeck status | net | bot | backup | update --pull | scan | report | watch | stb HOST`.
Kode keluar 0/1/2 (sehat/peringatan/gagal) dan `--json` tersedia untuk otomatisasi.

## Keamanan dan privasi

- **Jangan pernah** meng-commit `.env`, `memori.db` (berisi riwayat chat), atau `luna.log`. `.gitignore` sudah menolaknya.
- Sebelum commit: `opsdeck scan`. Pasang penjaga otomatis: `opsdeck scan --hook` (commit yang memuat rahasia akan ditolak).
- Kalau token atau kunci pernah terlihat di screenshot, repo, atau chat, anggap bocor dan buat yang baru.
- Disarankan repo **private** kalau persona dan pengaturanmu bersifat pribadi.

## Struktur

```
bot.py              bot Telegram
opsdeck.py          toolkit & menu
persona.example.txt contoh persona (salin jadi persona.txt)
.env.example        contoh konfigurasi
install.sh          pemasang cepat
requirements.txt    dependensi Python
```

Tambahkan berkas `LICENSE` sesuai keinginanmu sebelum repo dibuat publik.
