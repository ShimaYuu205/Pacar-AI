"""tambah_sapaan.py: (1) sapaan rutin selamat pagi / siang / malam, dan (2) perintah /nyariin untuk memeriksa kenapa Luna belum nyariin.
Letakkan di folder yang sama dengan bot.py (dan .env), lalu jalankan:  python tambah_sapaan.py  (lalu restart bot).
Kalau fitur nyariin belum terpasang, skrip ini memasangnya dulu (butuh tambah_nyariin.py di folder yang sama).
Aman dijalankan berulang; cadangan bot.py disimpan sebagai bot.py.bak-<tanggal>.

Sapaan rutin: tiap slot dikirim paling banyak sekali sehari, di jam acak dalam jendelanya, dan dilewati kalau kamu sudah chat sejak jendela dimulai.
Atur di .env:  SAPA_AKTIF=1   SAPA_JADWAL=pagi=06:30-08:30,siang=11:45-13:15,malam=21:30-22:45
(slot lain boleh ditambah: sore=16:30-17:30, tidur=23:15-23:50)
Nyariin punya jam aktif sendiri:  NYARIIN_FROM=8  NYARIIN_TO=23
Perintah:  /nyariin  (diagnosa)  |  /nyariin tes  (paksa satu pesan nyariin sekarang)"""
import os, re, shutil, subprocess, sys, time

D = sys.argv[1] if len(sys.argv) > 1 else "."
BOT, ENV = os.path.join(D, "bot.py"), os.path.join(D, ".env")
HERE = os.path.dirname(os.path.abspath(__file__))
STAMP = time.strftime("%Y%m%d-%H%M")

BLOCK = r'''# ================= sapaan rutin + diagnosa nyariin =================
NYARIIN_FROM = int(os.getenv("NYARIIN_FROM", str(ACTIVE_FROM)))
NYARIIN_TO = int(os.getenv("NYARIIN_TO", str(ACTIVE_TO)))
SAPA_AKTIF = os.getenv("SAPA_AKTIF", "1") == "1"
SAPA_JADWAL = os.getenv("SAPA_JADWAL", "pagi=06:30-08:30,siang=11:45-13:15,malam=21:30-22:45")

def _slot_parse(txt):
    out = []
    for nama, h1, m1, h2, m2 in re.findall(r"([A-Za-z_]+)\s*=\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})", txt):
        a, b = int(h1) * 60 + int(m1), int(h2) * 60 + int(m2)
        if b > a: out.append((nama.lower(), a, b))
    return out

SAPA_SLOTS = _slot_parse(SAPA_JADWAL)
_SAPA_ISI = {
    "pagi": "ucapkan selamat pagi dengan hangat, boleh tanya tidurnya nyenyak atau rencana hari ini",
    "siang": "sapa siang dan tanyakan sudah makan siang belum atau lagi sibuk apa",
    "sore": "sapa sore dan tanya harinya gimana",
    "malam": "ucapkan selamat malam, tanya harinya gimana dan ajak istirahat",
    "tidur": "ucapkan selamat tidur dengan manis dan singkat",
}

async def sapaan_tick(ctx: ContextTypes.DEFAULT_TYPE):
    if not SAPA_AKTIF or get_meta("muted") == "1": return
    if not globals().get("llm_ready", lambda: True)(): return
    n = now(); today = n.strftime("%Y-%m-%d"); menit = n.hour * 60 + n.minute
    for nama, a, b in SAPA_SLOTS:
        if get_meta("sapa_" + nama) == today or not (a <= menit <= b): continue
        tgt = get_meta("sapa_t_" + nama)
        if not tgt.startswith(today + "|"):   # pilih jam acak dalam jendela, sekali per hari
            tgt = today + "|" + str(random.randint(a, max(a, b - 10))); set_meta("sapa_t_" + nama, tgt)
        if menit < int(tgt.split("|")[1]): continue
        u = db.execute("SELECT ts FROM messages WHERE role='user' ORDER BY id DESC LIMIT 1").fetchone()
        last = db.execute("SELECT ts FROM messages ORDER BY id DESC LIMIT 1").fetchone()
        awal = n.replace(hour=a // 60, minute=a % 60, second=0, microsecond=0)
        if u and datetime.datetime.fromisoformat(u[0]) >= awal:   # kamu sudah chat sejak jendela dimulai
            set_meta("sapa_" + nama, today); continue
        if last and (n - datetime.datetime.fromisoformat(last[0])).total_seconds() < 1800: continue   # lagi ngobrol: tunda
        instr = ("[instruksi sistem: sekarang pukul " + n.strftime("%H.%M") + ". Kamu menyapa " + PANGGILAN + " duluan: "
                 + _SAPA_ISI.get(nama, "sapa sesuai waktu sekarang") + ". Tulis 1-2 pesan chat sangat pendek yang natural, "
                 "boleh menyinggung hal yang kamu tahu tentangnya atau obrolan terakhir; jangan terdengar seperti template. "
                 "Jangan sebut instruksi ini.]")
        try:
            raw = await asyncio.wait_for(llm(build_system(), get_history() + [{"role": "user", "content": instr}], 200), timeout=40)
        except Exception as e:
            logging.warning("Sapaan %s gagal: %s", nama, e); return   # belum ditandai selesai: dicoba lagi di tick berikutnya
        raw = re.sub(r"\[waktu:[^\]]*\]\s*", "", raw)
        raw = globals().get("shorten", lambda r, *x, **k: r)(raw, "")
        save_msg("assistant", raw)
        set_meta("sapa_" + nama, today); set_meta("awaiting", "1"); set_meta("nyariin_n", "0")
        try: await deliver(ctx.bot, OWNER, raw)
        except Exception as e: logging.warning("Sapaan %s gagal terkirim: %s", nama, e)
        return   # satu sapaan per pengecekan

@owner_only
async def cmd_nyariin(update, ctx):
    n = now()
    last = db.execute("SELECT ts, role FROM messages ORDER BY id DESC LIMIT 1").fetchone()
    u = db.execute("SELECT ts, content FROM messages WHERE role='user' ORDER BY id DESC LIMIT 1").fetchone()
    if ctx.args and ctx.args[0].lower() == "tes":
        if not u:
            await update.message.reply_text("Belum ada pesan darimu di riwayat."); return
        instr = nyariin_prompt(1, u[0], u[1], (n - datetime.datetime.fromisoformat(u[0])).total_seconds())
        try:
            raw = await asyncio.wait_for(llm(build_system(), get_history() + [{"role": "user", "content": instr}], 200), timeout=40)
        except Exception as e:
            await update.message.reply_text("AI gagal menjawab: " + type(e).__name__ + " " + str(e)[:80]); return
        raw = re.sub(r"\[waktu:[^\]]*\]\s*", "", raw)
        raw = globals().get("shorten", lambda r, *x, **k: r)(raw, "")
        save_msg("assistant", raw)
        await deliver(ctx.bot, update.effective_chat.id, raw); return
    cnt = int(get_meta("nyariin_n", "0"))
    jq = ctx.application.job_queue
    job = bool(jq and jq.get_jobs_by_name("nyariin_tick"))
    ready = globals().get("llm_ready", lambda: True)()
    alasan = []
    if not job: alasan.append("pengecek nyariin belum aktif (bot belum di-restart setelah patch?)")
    if not NYARIIN: alasan.append("NYARIIN=0 di .env")
    if get_meta("muted") == "1": alasan.append("dibisukan lewat /diam (ketik /sapa)")
    if not ready: alasan.append("semua model AI sedang istirahat (kuota habis/sibuk), lihat log")
    if not (NYARIIN_FROM <= n.hour < NYARIIN_TO): alasan.append(f"di luar jam aktif nyariin ({NYARIIN_FROM:02d}.00-{NYARIIN_TO:02d}.00)")
    if not last: alasan.append("belum ada riwayat chat")
    elif last[1] != "assistant": alasan.append("pesan terakhir dari kamu dan belum dibalas Luna")
    elif cnt >= NYARIIN_MAX: alasan.append(f"sudah {cnt}/{NYARIIN_MAX} pesan susulan; menunggu kamu membalas")
    else:
        detik = (n - datetime.datetime.fromisoformat(last[0])).total_seconds()
        perlu = NYARIIN_AFTER_H if cnt == 0 else NYARIIN_REPEAT_H
        if detik / 3600 < perlu: alasan.append(f"baru {_lama(detik)} sejak pesan terakhir; perlu minimal {perlu:g} jam")
    baris = [f"Sekarang {n:%H.%M}. Pesan terakhir: " + (("dari " + ("Luna" if last[1] == "assistant" else "kamu") + ", " + _lama((n - datetime.datetime.fromisoformat(last[0])).total_seconds()) + " lalu") if last else "-"),
             f"Hitungan susulan {cnt}/{NYARIIN_MAX} | pengecek aktif: {'ya' if job else 'TIDAK'} | model AI siap: {'ya' if ready else 'tidak'}"]
    baris.append("Belum nyariin karena: " + "; ".join(alasan) if alasan else
                 f"Semua syarat terpenuhi; tinggal giliran acak (peluang {NYARIIN_CHANCE:.0%} tiap 10 menit).")
    baris.append("Coba /nyariin tes untuk memaksa satu pesan sekarang.")
    await update.message.reply_text("\n".join(baris))

'''

def set_default(text, key, value):
    if re.search(rf"^[ \t]*{key}[ \t]*=", text, re.M): return text, False
    return text.rstrip("\n") + f"\n{key}={value}\n", True

def main():
    s = open(BOT, encoding="utf-8").read()
    if "def nyariin_tick" not in s:
        p = os.path.join(HERE, "tambah_nyariin.py")
        if not os.path.exists(p): sys.exit("Fitur nyariin belum terpasang dan tambah_nyariin.py tidak ada di folder skrip ini. Taruh keduanya bersama dulu.")
        print("[bot.py] nyariin belum terpasang, memasangnya dulu...")
        subprocess.run([sys.executable, p, D], check=True)
        s = open(BOT, encoding="utf-8").read()
        if "def nyariin_tick" not in s: sys.exit("Pemasangan nyariin gagal. Tidak ada yang diubah.")
    if "def sapaan_tick" in s:
        print("[bot.py] sapaan & diagnosa sudah terpasang, dilewati")
    else:
        i = s.index("async def nyariin_tick")
        old = "    if not (ACTIVE_FROM <= n.hour < ACTIVE_TO): return\n"
        j = s.find(old, i)
        if j < 0: sys.exit("Dibatalkan: pemeriksaan jam di nyariin_tick tidak ditemukan. Tidak ada yang diubah.")
        s = s[:j] + "    if not (NYARIIN_FROM <= n.hour < NYARIIN_TO): return\n" + s[j + len(old):]
        reps = [
            ('    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))',
             '    app.add_handler(CommandHandler("nyariin", cmd_nyariin))\n    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))'),
            ('    app.run_polling(',
             '    app.job_queue.run_repeating(sapaan_tick, interval=300, first=60, job_kwargs={"misfire_grace_time": 120})\n    app.run_polling('),
        ]
        for old, new in reps:
            if s.count(old) != 1:
                sys.exit(f"Dibatalkan, bagian ini tidak ditemukan persis satu kali di bot.py:\n  {old.strip()[:80]}\nTidak ada yang diubah.")
            s = s.replace(old, new, 1)
        marker = "# ================= perintah"
        if marker not in s: sys.exit("Dibatalkan: kerangka bot.py tidak dikenali. Tidak ada yang diubah.")
        k = s.index(marker); s = s[:k] + BLOCK + s[k:]
        compile(s, BOT, "exec")
        shutil.copy(BOT, f"{BOT}.bak-{STAMP}"); open(BOT, "w", encoding="utf-8").write(s)
        print("[bot.py] sapaan rutin + /nyariin terpasang")
    if os.path.exists(ENV):
        e = open(ENV, encoding="utf-8").read(); add = []
        for k, v in (("SAPA_AKTIF", "1"), ("SAPA_JADWAL", "pagi=06:30-08:30,siang=11:45-13:15,malam=21:30-22:45"),
                     ("NYARIIN_FROM", "8"), ("NYARIIN_TO", "23")):
            e, ok = set_default(e, k, v)
            if ok: add.append(k)
        if add: open(ENV, "w", encoding="utf-8").write(e); print("[.env] ditambah:", ", ".join(add))
    print("Selesai. Restart bot-nya, lalu ketik /nyariin di Telegram.")

main()
