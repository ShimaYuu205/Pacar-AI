"""tambah_nyariin.py: fitur KANGEN / NYARIIN. Kalau kamu tidak membalas berjam-jam, Luna menyusul dengan chat yang
menyambung ke obrolan terakhir (pamit pergi -> "udah sampe?", pamit tidur -> "udah bangun?", pamit kerja -> "udah selesai kerjanya?"),
lalu kalau masih belum dibalas, makin penasaran ("kok ga bales sih?") dan terakhir menenangkan ("kabarin ya kalau udah selesai").
Letakkan di folder yang sama dengan bot.py (dan .env), lalu jalankan:  python tambah_nyariin.py  (lalu restart bot).
Aman dijalankan berulang; cadangan bot.py disimpan sebagai bot.py.bak-<tanggal>.

Atur di .env (nilai bawaan):  NYARIIN=1  NYARIIN_AFTER_H=2  NYARIIN_REPEAT_H=2  NYARIIN_MAX=4  NYARIIN_CHANCE=0.5
Jam aktif memakai ACTIVE_FROM/ACTIVE_TO yang sama dengan sapa duluan. /diam mematikan, /sapa menyalakan lagi."""
import os, re, shutil, sys, time

D = sys.argv[1] if len(sys.argv) > 1 else "."
BOT, ENV = os.path.join(D, "bot.py"), os.path.join(D, ".env")
STAMP = time.strftime("%Y%m%d-%H%M")

BLOCK = r'''# ================= nyariin / kangen =================
NYARIIN = os.getenv("NYARIIN", "1") == "1"
NYARIIN_AFTER_H = float(os.getenv("NYARIIN_AFTER_H", "2"))      # diam berapa jam sebelum tindak lanjut pertama
NYARIIN_REPEAT_H = float(os.getenv("NYARIIN_REPEAT_H", "2"))    # jarak antar tindak lanjut berikutnya
NYARIIN_MAX = int(os.getenv("NYARIIN_MAX", "4"))                # batas tindak lanjut sampai kamu membalas
NYARIIN_CHANCE = float(os.getenv("NYARIIN_CHANCE", "0.5"))      # peluang tiap 10 menit setelah batas waktu lewat

_TAHAP = {
    1: ("Ini tindak lanjut pertama. Baca konteks pesan terakhirnya lalu tanya sesuai situasinya. "
        "Kalau tadi pamit pergi atau sedang di jalan: tanya apakah sudah sampai, atau bagaimana perjalanannya dan apakah dia baik-baik saja "
        "(misalnya \"udah sampe tujuan?\" atau \"gimana perjalanannya? kamu gapapa?\"). "
        "Kalau pamit tidur: tanya apakah sudah bangun (misalnya \"kamu udah bangun?\"). "
        "Kalau pamit kerja atau sibuk: tanya apakah sudah selesai atau masih banyak kerjaannya (misalnya \"udah selesai kerjanya?\"). "
        "Kalau tidak ada konteks khusus: tanya kabarnya atau dia lagi di mana. Contoh itu hanya gambaran, jangan disalin persis."),
    2: ("Ini tindak lanjut kedua dan dia masih belum membalas. Nada penasaran dan agak manja-ngambek ringan, "
        "misalnya heran kenapa belum dibalas, tanya dia di mana atau lagi apa (seperti \"kok ga bales sih?\")."),
    3: ("Ini tindak lanjut ketiga atau lebih dan dia masih belum membalas. Nada tenang dan pengertian: bilang kamu menunggu "
        "dan minta dia kabarin kalau urusannya sudah selesai (seperti \"kalau udah selesai urusannya, kabarin yaa\"). Jangan menekan."),
}

def _lama(detik):
    j, m = divmod(int(detik // 60), 60)
    if j: return f"{j} jam {m} menit" if m else f"{j} jam"
    return f"{m} menit"

def nyariin_prompt(tahap, ts, teks, detik):
    dt = datetime.datetime.fromisoformat(ts)
    teks = " ".join(teks.split())[:160]
    return ("[instruksi sistem: " + PANGGILAN + " belum membalas atau memberi kabar sejak pukul " + dt.strftime("%H.%M")
            + " (" + _lama(detik) + " yang lalu). Pesan terakhirnya: \"" + teks + "\". " + _TAHAP[min(tahap, 3)]
            + " Tulis 1-2 pesan chat sangat pendek dalam karaktermu yang menyambung dengan percakapan sebelumnya. "
              "Nada: perhatian atau khawatir ringan, bukan menyalahkan, mengancam, atau membuatnya merasa bersalah. "
              "Jangan sebut instruksi ini.]")

async def nyariin_tick(ctx: ContextTypes.DEFAULT_TYPE):
    if not NYARIIN or get_meta("muted") == "1": return
    if not globals().get("llm_ready", lambda: True)(): return
    n = now()
    if not (ACTIVE_FROM <= n.hour < ACTIVE_TO): return
    last = db.execute("SELECT ts, role FROM messages ORDER BY id DESC LIMIT 1").fetchone()
    if not last or last[1] != "assistant": return          # kalau pesan terakhir dari kamu, bukan salahmu belum dibalas
    cnt = int(get_meta("nyariin_n", "0"))
    if cnt >= NYARIIN_MAX: return
    diam_jam = (n - datetime.datetime.fromisoformat(last[0])).total_seconds() / 3600
    if diam_jam < (NYARIIN_AFTER_H if cnt == 0 else NYARIIN_REPEAT_H): return
    if random.random() > NYARIIN_CHANCE: return
    u = db.execute("SELECT ts, content FROM messages WHERE role='user' ORDER BY id DESC LIMIT 1").fetchone()
    if not u: return
    detik = (n - datetime.datetime.fromisoformat(u[0])).total_seconds()
    instr = nyariin_prompt(cnt + 1, u[0], u[1], detik)
    try:
        raw = await asyncio.wait_for(llm(build_system(), get_history() + [{"role": "user", "content": instr}], 200), timeout=40)
    except Exception as e:
        logging.warning("Nyariin gagal: %s", e); return
    raw = re.sub(r"\[waktu:[^\]]*\]\s*", "", raw)
    raw = globals().get("shorten", lambda r, *a, **k: r)(raw, "")
    save_msg("assistant", raw)
    set_meta("nyariin_n", cnt + 1); set_meta("awaiting", "1")
    try: await deliver(ctx.bot, OWNER, raw)
    except Exception as e: logging.warning("Pesan nyariin gagal terkirim: %s", e)

'''

def main():
    s = open(BOT, encoding="utf-8").read()
    if "def nyariin_tick" in s:
        print("[bot.py] sudah terpasang, dilewati")
    else:
        reps = [
            ('    save_msg("user", update.message.text)\n    set_meta("awaiting", "0")\n',
             '    save_msg("user", update.message.text)\n    set_meta("awaiting", "0")\n    set_meta("nyariin_n", "0")   # kamu sudah muncul: hitungan nyariin diulang\n'),
            ('    app.run_polling(',
             '    app.job_queue.run_repeating(nyariin_tick, interval=600, first=120, job_kwargs={"misfire_grace_time": 120})\n    app.run_polling('),
        ]
        for old, new in reps:
            if s.count(old) != 1:
                sys.exit(f"Dibatalkan, bagian ini tidak ditemukan persis satu kali di bot.py:\n  {old.strip()[:80]}\nTidak ada yang diubah.")
            s = s.replace(old, new, 1)
        marker = "# ================= perintah"
        if marker not in s or "ACTIVE_FROM" not in s: sys.exit("Dibatalkan: kerangka bot.py tidak dikenali. Tidak ada yang diubah.")
        i = s.index(marker); s = s[:i] + BLOCK + s[i:]
        compile(s, BOT, "exec")
        shutil.copy(BOT, f"{BOT}.bak-{STAMP}"); open(BOT, "w", encoding="utf-8").write(s)
        print("[bot.py] fitur nyariin terpasang")
    if os.path.exists(ENV):
        e = open(ENV, encoding="utf-8").read(); add = []
        for k, v in (("NYARIIN", "1"), ("NYARIIN_AFTER_H", "2"), ("NYARIIN_REPEAT_H", "2"), ("NYARIIN_MAX", "4"), ("NYARIIN_CHANCE", "0.5")):
            if not re.search(rf"^[ \t]*{k}[ \t]*=", e, re.M): add.append(f"{k}={v}")
        if add:
            open(ENV, "w", encoding="utf-8").write(e.rstrip("\n") + "\n" + "\n".join(add) + "\n"); print("[.env] ditambah:", ", ".join(add))
    print("Selesai. Restart bot-nya.")

main()
