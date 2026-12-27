"""tambah_pengingat.py: menambah fitur PENGINGAT ke bot.py milikmu.
Letakkan di folder yang sama dengan bot.py, lalu jalankan:  python tambah_pengingat.py  (lalu restart bot).
Aman dijalankan berulang; cadangan disimpan sebagai bot.py.bak-<tanggal>. Tidak mengubah persona atau .env.

Cara pakai di Telegram:
  Ngobrol biasa : "ingatkan aku jam 19:11 untuk makan", "besok jam 7 pagi ingetin minum obat", "30 menit lagi bangunin aku"
  Perintah      : /ingatkan 19:11 makan   |   /pengingat (lihat daftar)   |   /batal <nomor>"""
import os, shutil, sys, time

D = sys.argv[1] if len(sys.argv) > 1 else "."
BOT = os.path.join(D, "bot.py")

BLOCK = r'''# ================= pengingat =================
REMINDER_RULES = """
- Kalau pengguna minta diingatkan sesuatu pada waktu tertentu (misalnya "ingatkan aku jam 19.11 makan" atau "30 menit lagi bangunin aku"), tulis tag [INGATKAN: YYYY-MM-DD HH:MM | isi pengingat singkat] di akhir balasan. Hitung tanggal dan jam dari WAKTU SAAT INI (format 24 jam; "besok" = tanggal berikutnya; "30 menit lagi" = sekarang ditambah 30 menit). Konfirmasi singkat dalam karaktermu; sistem yang akan mengirim pengingatnya tepat waktu. Kalau jamnya tidak jelas, tanyakan dulu dan jangan menulis tag."""

REM_TAG = re.compile(r"\[INGATKAN:\s*(\d{4}-\d{2}-\d{2})[ T](\d{1,2}[:.]\d{2})\s*\|\s*([^\]]{1,200})\]", re.I)
INTENT_RE = re.compile(r"\b(?:ingatkan|ingetin|ingatin|reminder|remind)\b", re.I)
_JAM_RE = re.compile(r"\b(?:jam|pukul|pkl)\s*(\d{1,2})(?:\s*[.:]\s*(\d{2}))?(?!\d)", re.I)
_HM_RE = re.compile(r"(?<![\d.:])(\d{1,2})\s*[.:]\s*(\d{2})(?![\d.:])")
_REL_RE = re.compile(r"\b(\d+)\s*(detik|menit|jam)\s*(?:lagi|kemudian|dari sekarang)\b", re.I)
_REL2_RE = re.compile(r"\b(setengah\s*jam|sejam|sepuluh\s*menit)\s*lagi\b", re.I)
_HINT_RE = re.compile(r"\b(pagi|siang|sore|malam)\b", re.I)
_DAY_RE = re.compile(r"\b(besok|lusa)\b", re.I)
_FILLER_RE = re.compile(r"\b(?:aku|saya|gue|gw|ku|dong|ya|yah|deh|tolong|please|nanti|nih|sih)\b", re.I)
RHARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
RBULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

db.execute("CREATE TABLE IF NOT EXISTS reminders(id INTEGER PRIMARY KEY, due TEXT, text TEXT, sent INTEGER DEFAULT 0, tries INTEGER DEFAULT 0)")
db.commit()

def add_reminder(due, what):
    ds = due.isoformat(timespec="seconds")
    r = db.execute("SELECT id FROM reminders WHERE sent=0 AND due=? AND text=?", (ds, what)).fetchone()
    if r: return r[0]
    cur = db.execute("INSERT INTO reminders(due,text) VALUES(?,?)", (ds, what)); db.commit()
    return cur.lastrowid

def fmt_due(due, n=None):
    n = n or now()
    d = (due.date() - n.date()).days
    if d == 0: return f"hari ini {due:%H.%M}"
    if d == 1: return f"besok {due:%H.%M}"
    return f"{RHARI[due.weekday()]} {due.day} {RBULAN[due.month - 1]} {due:%H.%M}"

def parse_reminder(text, n):
    """Baca waktu & isi pengingat dari kalimat biasa. Hasil: (waktu, isi) atau None."""
    m, m2 = _REL_RE.search(text), _REL2_RE.search(text)
    if m:
        unit = {"detik": "seconds", "menit": "minutes", "jam": "hours"}[m.group(2).lower()]
        due, span = n + datetime.timedelta(**{unit: int(m.group(1))}), m.span()
    elif m2:
        w = re.sub(r"\s+", "", m2.group(1).lower())
        due, span = n + datetime.timedelta(minutes=30 if w == "setengahjam" else 60 if w == "sejam" else 10), m2.span()
    else:
        mm = _JAM_RE.search(text) or _HM_RE.search(text)
        if not mm: return None
        h, mi, span = int(mm.group(1)), int(mm.group(2) or 0), mm.span()
        if h > 23 or mi > 59: return None
        adj = re.match(r"\s*(pagi|siang|sore|malam)\b", text[span[1]:], re.I)
        if adj:
            hint, span = adj.group(1).lower(), (span[0], span[1] + adj.end())
        else:
            anyhint = _HINT_RE.search(text); hint = anyhint.group(1).lower() if anyhint else None
        day = _DAY_RE.search(text)
        offs = {"besok": 1, "lusa": 2}[day.group(1).lower()] if day else 0
        if hint == "pagi": h = 0 if h == 12 else h
        elif hint == "siang": h = h + 12 if h <= 6 else h
        elif hint == "sore": h = h + 12 if h < 12 else h
        elif hint == "malam": h = 0 if h == 12 else (h + 12 if 6 <= h <= 11 else h)
        due = (n + datetime.timedelta(days=offs)).replace(hour=h, minute=mi, second=0, microsecond=0)
        if hint is None and h < 12 and offs == 0 and due <= n:   # "jam 7" tanpa keterangan: coba versi sore/malam dulu
            alt = due.replace(hour=h + 12)
            if alt > n: due = alt
        if due <= n:
            if offs: return None
            due += datetime.timedelta(days=1)
    rest = text[:span[0]] + " " + text[span[1]:]
    rest = re.sub(r"\bhari ini\b", " ", _DAY_RE.sub(" ", INTENT_RE.sub(" ", rest)), flags=re.I)
    m3 = re.search(r"\b(?:untuk|buat|supaya|agar|biar)\s+(.+)$", rest, re.I)
    what = _FILLER_RE.sub(" ", m3.group(1) if m3 else rest)
    what = re.sub(r"[\s,;:.\-]+", " ", what).strip(" ,.;:-")
    return due, (what or "pengingat")

def recent_user_text():
    rows = db.execute("SELECT role,content FROM messages ORDER BY id DESC LIMIT 8").fetchall()[1:]   # lewati balasan yang baru disimpan
    out = []
    for role, content in rows:
        if role != "user": break
        out.append(content)
    return "\n".join(reversed(out))

def capture_reminders(raw):
    """Simpan pengingat dari tag di balasan AI; kalau tidak ada, coba baca langsung dari pesanmu."""
    made, warn, n = [], [], now()
    def save(due, what):
        rid = add_reminder(due, what)
        made.append(f"⏰ Pengingat #{rid} tersimpan: {fmt_due(due, n)}, \"{what}\"")
    for d, hm, what in REM_TAG.findall(raw):
        try:
            h, mi = re.split(r"[.:]", hm)
            due = datetime.datetime.fromisoformat(d).replace(hour=int(h), minute=int(mi), tzinfo=TZ)
        except Exception:
            continue
        if due > n: save(due, what.strip())
    if not made:
        user_text = recent_user_text()
        if INTENT_RE.search(user_text):
            p = parse_reminder(user_text, n)
            if p: save(*p)
            else: warn.append("⚠️ Aku belum berhasil menyimpan pengingatnya (jamnya kurang jelas). Coba tulis misalnya: /ingatkan 19:11 makan")
    return made, warn

async def check_reminders(ctx: ContextTypes.DEFAULT_TYPE):
    n = now()
    for rid, due_s, what, tries in db.execute("SELECT id,due,text,tries FROM reminders WHERE sent=0 ORDER BY due").fetchall():
        due = datetime.datetime.fromisoformat(due_s)
        if due > n: continue
        late = int((n - due).total_seconds() // 60)
        if late > 1440 or tries >= 10:   # sudah terlalu lama / gagal terus: lepaskan
            db.execute("UPDATE reminders SET sent=1 WHERE id=?", (rid,)); db.commit(); continue
        db.execute("UPDATE reminders SET tries=tries+1 WHERE id=?", (rid,)); db.commit()
        raw = None
        if globals().get("llm_ready", lambda: True)():
            try:
                telat = f" (terlambat {late} menit karena bot sempat mati; sebutkan itu singkat)" if late >= 5 else ""
                instr = (f"[instruksi sistem: sekarang waktunya mengingatkan {PANGGILAN}: \"{what}\"{telat}. Tulis 1-2 pesan chat "
                         "pendek dalam karaktermu untuk mengingatkannya sekarang. Jangan menulis tag apa pun.]")
                raw = await asyncio.wait_for(llm(build_system(), get_history() + [{"role": "user", "content": instr}], 200), timeout=25)
                raw = re.sub(r"\[waktu:[^\]]*\]\s*", "", raw)
            except Exception as e:
                logging.warning("Pengingat #%s: AI gagal, pakai pesan biasa (%s)", rid, e)
        if not raw:
            raw = f"⏰ Pengingat: {what}" + (f" (telat {late} menit, maaf ya)" if late >= 5 else "")
        try:
            await deliver(ctx.bot, OWNER, raw)
        except Exception as e:
            logging.warning("Pengingat #%s gagal terkirim, dicoba lagi: %s", rid, e); continue
        save_msg("assistant", raw)
        db.execute("UPDATE reminders SET sent=1 WHERE id=?", (rid,)); db.commit()

@owner_only
async def cmd_ingatkan(update, ctx):
    text = " ".join(ctx.args).strip()
    p = parse_reminder("ingatkan " + text, now()) if text else None
    if not p:
        await update.message.reply_text("Pakai: /ingatkan <waktu> <isi>\nContoh:\n/ingatkan 19:11 makan\n/ingatkan besok jam 7 pagi minum obat\n/ingatkan 30 menit lagi cek oven")
        return
    rid = add_reminder(*p)
    await update.message.reply_text(f"⏰ Pengingat #{rid} tersimpan: {fmt_due(p[0])}, \"{p[1]}\"")

@owner_only
async def cmd_pengingat(update, ctx):
    rows = db.execute("SELECT id,due,text FROM reminders WHERE sent=0 ORDER BY due").fetchall()
    await update.message.reply_text("\n".join(f"#{i}  {fmt_due(datetime.datetime.fromisoformat(d))}  {t}" for i, d, t in rows)
                                    or "Belum ada pengingat aktif.")

@owner_only
async def cmd_batal(update, ctx):
    if not ctx.args or not ctx.args[0].lstrip("#").isdigit():
        await update.message.reply_text("Pakai: /batal <nomor>  (lihat nomor di /pengingat)"); return
    k = db.execute("DELETE FROM reminders WHERE id=? AND sent=0", (int(ctx.args[0].lstrip("#")),)).rowcount; db.commit()
    await update.message.reply_text("Pengingat dibatalkan." if k else "Nomor itu tidak ditemukan.")

'''

def main():
    s = open(BOT, encoding="utf-8").read()
    if "def check_reminders" in s:
        sys.exit("Fitur pengingat sudah terpasang, tidak ada yang diubah.")
    reps = [
        ('    text = TAG.sub("", text).strip()', '    text = REM_TAG.sub("", TAG.sub("", text)).strip()'),
        ('    save_msg("assistant", raw)\n    try:\n        await deliver(bot, chat_id, raw)\n',
         '    save_msg("assistant", raw)\n    made, warn = capture_reminders(raw)\n    try:\n        await deliver(bot, chat_id, raw)\n'
         '        for note in made + warn:\n            await tg(bot.send_message, chat_id, note)\n'),
        ('rules = MECHANICS + (IMAGE_RULES if IMAGE_PROVIDER != "none" else "")',
         'rules = MECHANICS + (IMAGE_RULES if IMAGE_PROVIDER != "none" else "") + REMINDER_RULES'),
        ('("status", cmd_status)]:', '("status", cmd_status),\n                     ("ingatkan", cmd_ingatkan), ("pengingat", cmd_pengingat), ("batal", cmd_batal)]:'),
        ('    app.run_polling(', '    app.job_queue.run_repeating(check_reminders, interval=30, first=10, job_kwargs={"misfire_grace_time": 60})\n    app.run_polling('),
    ]
    for old, new in reps:
        if s.count(old) != 1:
            sys.exit(f"Dibatalkan, bagian ini tidak ditemukan persis satu kali di bot.py:\n  {old.strip()[:80]}\nTidak ada yang diubah.")
        s = s.replace(old, new, 1)
    marker = "# ================= perintah"
    if marker not in s: sys.exit("Dibatalkan: penanda bagian perintah tidak ditemukan. Tidak ada yang diubah.")
    i = s.index(marker); s = s[:i] + BLOCK + s[i:]
    compile(s, BOT, "exec")   # pastikan tidak ada kesalahan sintaks sebelum menulis
    shutil.copy(BOT, f"{BOT}.bak-{time.strftime('%Y%m%d-%H%M')}")
    open(BOT, "w", encoding="utf-8").write(s)
    print("Fitur pengingat terpasang. Restart bot-nya, lalu coba: /ingatkan 19:11 makan")

main()
