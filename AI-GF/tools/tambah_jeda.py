"""tambah_jeda.py: bikin Luna membalas dengan jeda ala manusia (tidak langsung nyamber).
Letakkan di folder yang sama dengan bot.py (dan .env), lalu jalankan:  python tambah_jeda.py  (lalu restart bot).
Aman dijalankan berulang; cadangan bot.py disimpan sebagai bot.py.bak-<tanggal>.

Yang berubah:
  1. Menunggu kamu selesai mengetik: jendela tunggu DEBOUNCE (jadi 6 detik) dan diulang setiap kamu kirim pesan lagi.
  2. "Baca dulu": jeda acak 1,5-5 detik sebelum indikator mengetik muncul.
  3. Mengetik sebanding panjang pesan (0,06 detik/huruf), indikator tetap menyala, dan ada jeda antar gelembung.
  4. Kalau kamu kirim pesan lagi saat dia masih menyiapkan/mengetik, balasan dibatalkan lalu dibuat ulang dengan pesan barumu.
Atur di .env:  DEBOUNCE, READ_DELAY_MIN, READ_DELAY_MAX, TYPE_SPEED"""
import os, re, shutil, sys, time

D = sys.argv[1] if len(sys.argv) > 1 else "."
BOT, ENV = os.path.join(D, "bot.py"), os.path.join(D, ".env")
STAMP = time.strftime("%Y%m%d-%H%M")

BLOCK = '''# ================= jeda ala manusia =================
READ_DELAY_MIN = float(os.getenv("READ_DELAY_MIN", "1.5"))   # jeda "baca dulu" sebelum mulai mengetik
READ_DELAY_MAX = float(os.getenv("READ_DELAY_MAX", "5"))
TYPE_SPEED = float(os.getenv("TYPE_SPEED", "0.06"))           # detik per huruf saat "mengetik"

'''

NEW_SEND = '''async def send_bubbles(bot, chat_id, parts):
    for i, p in enumerate(parts):
        end = time.time() + min(0.8 + len(p) * TYPE_SPEED, 8.0)   # lama "mengetik" sebanding panjang pesan
        while True:
            await typing(bot, chat_id)                             # indikator 'mengetik' dijaga tetap menyala
            left = end - time.time()
            if left <= 0: break
            await asyncio.sleep(min(4.0, left))
        await tg(bot.send_message, chat_id, p)
        if i < len(parts) - 1:
            await asyncio.sleep(random.uniform(0.4, 1.2))          # jeda antar gelembung

'''

def set_env(text, key, value, only_if_lower=False):
    pat = re.compile(rf"^[ \t]*{key}[ \t]*=(.*)$", re.M)
    m = pat.search(text)
    if m:
        if only_if_lower:
            try:
                if float(m.group(1).strip()) >= float(value): return text
            except ValueError: pass
        return pat.sub(f"{key}={value}", text, count=1)
    return text.rstrip("\n") + f"\n{key}={value}\n"

def main():
    s = open(BOT, encoding="utf-8").read()
    if "READ_DELAY_MIN" in s:
        print("[bot.py] sudah terpasang, dilewati")
    else:
        old = "        await asyncio.sleep(DEBOUNCE)\n        await typing(bot, chat_id)\n"
        if s.count(old) != 1 or "async def send_bubbles" not in s or "# ================= perintah" not in s:
            sys.exit("Dibatalkan: kerangka bot.py tidak dikenali (fungsi respond/send_bubbles). Tidak ada yang diubah.")
        s = s.replace(old, "        await asyncio.sleep(DEBOUNCE)   # tunggu kamu selesai mengetik\n"
                           "        await asyncio.sleep(random.uniform(READ_DELAY_MIN, READ_DELAY_MAX))   # 'baca dulu'\n"
                           "        await typing(bot, chat_id)\n", 1)
        a = s.index("async def send_bubbles"); b = s.index("async def deliver", a)
        s = s[:a] + NEW_SEND + s[b:]
        s = re.sub(r'(os\.getenv\("DEBOUNCE", ")[^"]*("\))', r'\g<1>6\g<2>', s, count=1)
        i = s.index("# ================= perintah"); s = s[:i] + BLOCK + s[i:]
        if not re.search(r"^import [^\n]*\btime\b", s, re.M): s = "import time\n" + s
        compile(s, BOT, "exec")
        shutil.copy(BOT, f"{BOT}.bak-{STAMP}"); open(BOT, "w", encoding="utf-8").write(s)
        print("[bot.py] jeda ala manusia terpasang")
    if os.path.exists(ENV):
        e = open(ENV, encoding="utf-8").read()
        e = set_env(e, "DEBOUNCE", "6", only_if_lower=True)
        for k, v in (("READ_DELAY_MIN", "1.5"), ("READ_DELAY_MAX", "5"), ("TYPE_SPEED", "0.06")):
            if not re.search(rf"^[ \t]*{k}[ \t]*=", e, re.M): e = e.rstrip("\n") + f"\n{k}={v}\n"
        open(ENV, "w", encoding="utf-8").write(e)
        print("[.env] DEBOUNCE=6 (kalau sebelumnya lebih kecil), READ_DELAY_MIN/MAX, TYPE_SPEED")
    print("Selesai. Restart bot-nya.")

main()
