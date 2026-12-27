# tools/: skrip Python tambahan

Skrip pembaruan bertahap untuk `bot.py` versi lama. Pada versi terbaru semuanya sudah menyatu di `bot.py`, jadi biasanya tidak perlu dijalankan.
Pemakaian (dari folder `AI-GF/`): `python tools/NAMA_SKRIP.py .`  (cadangan otomatis `bot.py.bak-TANGGAL`).

| Skrip | Fungsi |
|---|---|
| terapkan.py | kuota 429, kesadaran waktu, pengakuan jujur, setelan .env |
| tambah_pengingat.py | pengingat ("ingatkan aku jam 19:11 ...") |
| perpendek.py | balasan singkat ala chat |
| tambah_jeda.py | jeda mengetik ala manusia |
| tambah_nyariin.py | nyariin / kangen |
| tambah_sapaan.py | sapaan pagi-siang-malam dan perintah /nyariin |
| tambah_suara.py | voice note dua arah |
| tambah_pulih.py | balas pesan yang terlewat saat bot mati |
| patch_fix.py | perbaikan awal penanganan kuota |
