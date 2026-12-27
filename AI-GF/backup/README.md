# backup/: riwayat versi bot

Setiap versi bot disimpan di folder sendiri (`v1.0/`, `v1.1/`, ...) berisi `bot.py` pada versi itu, contoh konfigurasi, dan `CATATAN.md`.
Daftar perubahan ada di `CHANGELOG.md`. Folder ini diterbitkan ke GitHub supaya pengguna bisa mencoba versi lama maupun terbaru:

- Saat `opsdeck setup`, pemasang menawarkan: terbaru, rilis bertanda (tag), atau salinan lama dari folder ini.
- Pemilik repo menyimpan versi baru dengan: `opsdeck snapshot 1.2 --note "ringkasan perubahan"`.

Catatan: `arsip-lokal/` berisi salinan pribadi di perangkatmu dan tidak ikut ke GitHub.
