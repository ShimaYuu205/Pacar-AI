#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock
cd /data/data/com.termux/files/home/luna/AI-GF || exit 1
while true; do
  python bot.py >> luna.log 2>&1
  echo 'bot berhenti, mulai ulang 10 detik lagi' >> luna.log
  sleep 10
done
