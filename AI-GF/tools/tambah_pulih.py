"""tambah_pulih.py: ketahanan saat bot mati / baru menyala.
Letakkan di folder yang sama dengan bot.py, jalankan:  python tambah_pulih.py  (lalu restart bot). Cadangan: bot.py.bak-<tanggal>.

Yang diperbaiki:
  1. Pesan yang kamu kirim saat bot mati dicatat dengan JAM ASLI pengiriman (bukan jam bot memprosesnya), jadi hitungan waktu,
     penanda [waktu: ...], dan nyariin tetap benar.
  2. Anti-ganda: pesan yang sama tidak diproses dua kali kalau Telegram mengirim ulang setelah bot dihentikan paksa.
  3. Kalau pesanmu baru dibalas lama setelahnya, Luna tahu dan boleh minta maaf singkat ('baru sempat bales').
  4. Balas yang terlewat: kalau pesan terakhir di riwayat dari kamu dan belum dibalas (AI sempat error atau kuota habis, atau bot
     mati di tengah jalan), bot membalasnya otomatis, diam-diam mencoba maksimal 5 kali, untuk pesan berumur 3 menit sampai 12 jam."""
import os, shutil, sys, time

D = sys.argv[1] if len(sys.argv) > 1 else "."
BOT = os.path.join(D, "bot.py")
STAMP = time.strftime("%Y%m%d-%H%M")

OLD_SAVE = ('def save_msg(role, content):\n'
            '    db.execute("INSERT INTO messages(ts,role,content) VALUES(?,?,?)", (now().isoformat(timespec="seconds"), role, content)); db.commit()\n')
NEW_SAVE = ('def save_msg(role, content, ts=None):\n'
            '    db.execute("INSERT INTO messages(ts,role,content) VALUES(?,?,?)", ((ts or now()).isoformat(timespec="seconds"), role, content)); db.commit()\n')

BLOCK = r'''# ================= pulih setelah bot mati =================
import hashlib

def msg_ts(update):
    """Jam asli pesan dikirim (bukan jam bot memprosesnya)."""
    try:
        d = update.message.date
        return d.astimezone(TZ) if d else None
    except Exception:
        return None

def seen_update(update):
    """True kalau update ini sudah pernah diproses (Telegram kadang mengirim ulang setelah bot dihentikan paksa)."""
    uid = getattr(update, "update_id", None)
    if not isinstance(uid, int): return False
    key = "last_update_id_" + hashlib.sha1(TOKEN.encode()).hexdigest()[:8]   # per bot, supaya ganti token tidak mengunci
    if uid <= int(get_meta(key, "0") or 0): return True
    set_meta(key, uid)
    return False

def _lama_txt(detik):
    j, m = divmod(int(detik // 60), 60)
    if j: return f"{j} jam {m} menit" if m else f"{j} jam"
    return f"{m} menit"

def late_note():
    last = db.execute("SELECT ts, role FROM messages ORDER BY id DESC LIMIT 1").fetchone()
    if not last or last[1] != "user": return ""
    detik = (now() - datetime.datetime.fromisoformat(last[0])).total_seconds()
    if detik < 600: return ""
    return ("\n\nCATATAN: pesan terakhir " + PANGGILAN + " dikirim " + _lama_txt(detik) + " yang lalu dan baru sekarang sempat kamu balas "
            "(kamu sempat tidak aktif). Kalau pas, boleh minta maaf singkat karena baru membalas, jangan berlebihan.")

_build_system_orig = build_system
def build_system():
    return _build_system_orig() + late_note()

async def balas_tertinggal(ctx: ContextTypes.DEFAULT_TYPE):
    """Balas pesanmu yang belum sempat dibalas (AI sempat error, kuota habis, atau bot mati di tengah jalan)."""
    t = pending["task"]
    if t and not t.done(): return
    last = db.execute("SELECT ts, role FROM messages ORDER BY id DESC LIMIT 1").fetchone()
    if not last or last[1] != "user": return
    umur = (now() - datetime.datetime.fromisoformat(last[0])).total_seconds()
    if umur < 180 or umur > 43200: return
    if not globals().get("llm_ready", lambda: True)(): return
    if get_meta("pulih_untuk") != last[0]:
        set_meta("pulih_untuk", last[0]); set_meta("pulih_n", "0")
    n = int(get_meta("pulih_n", "0"))
    if n >= 5: return
    set_meta("pulih_n", n + 1)
    try:
        raw = await asyncio.wait_for(llm(build_system(), get_history(), 400), timeout=60)
    except Exception as e:
        logging.warning("Balas tertinggal gagal (%s/5): %s", n + 1, e); return
    raw = re.sub(r"\[waktu:[^\]]*\]\s*", "", raw)
    raw = globals().get("shorten", lambda r, *a, **k: r)(raw)
    save_msg("assistant", raw)
    made, warn = capture_reminders(raw) if "capture_reminders" in globals() else ([], [])
    try:
        await deliver(ctx.bot, OWNER, raw)
        for note in made + warn:
            await tg(ctx.bot.send_message, OWNER, note)
    except Exception as e:
        logging.warning("Balasan tertinggal gagal terkirim: %s", e)

'''

def main():
    s = open(BOT, encoding="utf-8").read()
    if "def balas_tertinggal" in s:
        sys.exit("Sudah terpasang, tidak ada yang diubah.")
    reps = [
        (OLD_SAVE, NEW_SAVE),
        ("async def on_text(update, ctx):\n", "async def on_text(update, ctx):\n    if seen_update(update): return\n"),
        ('    save_msg("user", update.message.text)\n', '    save_msg("user", update.message.text, msg_ts(update))\n'),
        ('    app.run_polling(', '    app.job_queue.run_repeating(balas_tertinggal, interval=120, first=45, job_kwargs={"misfire_grace_time": 120})\n    app.run_polling('),
    ]
    if "async def on_voice" in s:
        reps += [("async def on_voice(update, ctx):\n", "async def on_voice(update, ctx):\n    if seen_update(update): return\n"),
                 ('    save_msg("user", text)\n', '    save_msg("user", text, msg_ts(update))\n')]
    for old, new in reps:
        if s.count(old) != 1:
            sys.exit(f"Dibatalkan, bagian ini tidak ditemukan persis satu kali di bot.py:\n  {old.strip()[:80]}\nTidak ada yang diubah.")
        s = s.replace(old, new, 1)
    marker = "# ================= perintah"
    if marker not in s or "pending = {" not in s or "def build_system" not in s: sys.exit("Dibatalkan: kerangka bot.py tidak dikenali. Tidak ada yang diubah.")
    k = s.index(marker); s = s[:k] + BLOCK + s[k:]
    compile(s, BOT, "exec")
    shutil.copy(BOT, f"{BOT}.bak-{STAMP}"); open(BOT, "w", encoding="utf-8").write(s)
    print("Terpasang. Restart bot-nya.")

main()
