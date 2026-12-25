#!/bin/sh
# Pemasang cepat: paket, dependensi Python, berkas awal, dan perintah 'opsdeck'.
set -e
cd "$(dirname "$0")"

case "$PREFIX" in
  *com.termux*)
    echo "==> Termux terdeteksi"
    pkg install -y python git tmux ffmpeg
    AIOHTTP_NO_EXTENSIONS=1 MULTIDICT_NO_EXTENSIONS=1 YARL_NO_EXTENSIONS=1 \
    FROZENLIST_NO_EXTENSIONS=1 PROPCACHE_NO_EXTENSIONS=1 pip install -r requirements.txt
    PY=python
    ;;
  *)
    echo "==> Linux terdeteksi (butuh: python3, python3-venv, git, tmux; ffmpeg opsional)"
    PY=$(command -v python3 || command -v python)
    $PY -m venv venv
    . venv/bin/activate
    pip install -r requirements.txt
    PY=python
    ;;
esac

[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "==> .env dibuat dari contoh"; }
[ -f persona.txt ] || { cp persona.example.txt persona.txt; echo "==> persona.txt dibuat dari contoh"; }

$PY opsdeck.py install
echo
echo "Selesai. Ketik: opsdeck   (menu 7 untuk mengisi token dan kunci, menu 5 untuk menyalakan bot)"
