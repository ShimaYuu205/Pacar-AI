"""terapkan.py: pembaruan untuk bot Luna milikmu.
Letakkan di folder yang sama dengan bot.py, persona.txt, dan .env, lalu jalankan:  python terapkan.py
(atau: python terapkan.py /path/ke/folder). Aman dijalankan berulang kali.

Yang dilakukan:
  A. Kuota harian Gemini (429): model diistirahatkan sampai reset, tanpa coba-ulang sia-sia.
  B. Kesadaran waktu: AI selalu tahu hari, tanggal, jam, dan bagian hari (pagi/siang/sore/malam),
     dan pesanmu diberi penanda waktu supaya dia tidak "terjebak" suasana obrolan semalam.
  C. Pengakuan jujur: tetap in-character, tapi mengaku AI kalau ditanya serius atau kamu terpuruk.
  D. .env: TEMPERATURE=1.1 dan EXTRACT_EVERY=20 (nilai lain, termasuk kunci rahasia, tidak diubah).
Cadangan bot.py dan persona.txt disimpan dengan akhiran .bak-<tanggal>."""
import os, re, sys, shutil, time

D = sys.argv[1] if len(sys.argv) > 1 else "."
BOT, PERSONA, ENV = (os.path.join(D, f) for f in ("bot.py", "persona.txt", ".env"))
STAMP = time.strftime("%Y%m%d-%H%M")

def read(p): return open(p, encoding="utf-8").read()
def write(p, s): open(p, "w", encoding="utf-8").write(s)

def between(text, start, end, new):
    a = text.index(start); b = text.index(end, a)
    return text[:a] + new + text[b:]

# ---------------------------------------------------------------- A. kuota 429
def step_a(s):
    if "def llm_ready" in s: return s, "sudah ada"
    s = between(s, "class ApiError(Exception):", "def resolve_gemini_model", '''class ApiError(Exception):
    def __init__(self, code, retry_after=None, daily=False):
        super().__init__(f"HTTP {code}"); self.code = code; self.retry_after = retry_after; self.daily = daily

def _check(r):
    if r.is_error:
        logging.warning("API %s: %s", r.status_code, " ".join(r.text.split())[:140])
        retry_after, daily = None, False
        if r.status_code == 429:
            m = re.search(r'"retryDelay":\\s*"(\\d+(?:\\.\\d+)?)s"', r.text)
            retry_after = float(m.group(1)) if m else None
            daily = "perday" in r.text.lower().replace(" ", "") or "per day" in r.text.lower()
        raise ApiError(r.status_code, retry_after, daily)

''')
    s = between(s, "cooldown = {}", "def build_system", '''cooldown = {}   # model -> waktu (epoch) sampai kapan diistirahatkan

def llm_ready():
    return any(cooldown.get(m, 0) <= time.time() for m in [MODEL] + FALLBACKS)

async def llm(system, messages, max_tokens=500, temp="default"):
    t = TEMP if temp == "default" else temp
    models = [MODEL] + [m for m in FALLBACKS if m != MODEL]
    ready = [m for m in models if cooldown.get(m, 0) <= time.time()]
    if ready:
        models = ready + [m for m in models if m not in ready]
    else:   # semua sedang istirahat: coba satu saja yang paling cepat pulih
        models = [min(models, key=lambda m: cooldown[m])]
    last = None
    for i, model in enumerate(models):
        attempts = 2 if i < len(models) - 1 else 3
        rest = MODEL_COOLDOWN
        for attempt in range(attempts):
            try:
                out = await _BACKENDS[PROVIDER](system, messages, max_tokens, model, t)
                cooldown.pop(model, None)
                return out.strip()
            except ApiError as e:
                if e.code not in RETRY_CODES: raise
                last = e
                if e.code == 429:   # kuota habis: percuma dicoba ulang
                    rest = min(e.retry_after or (3600 if e.daily else 30), 86400) + 1
                    break
            except httpx.TransportError as e:
                last = e
            if attempt < attempts - 1:
                await asyncio.sleep(1.5 * (attempt + 1))
        cooldown[model] = time.time() + rest
        logging.warning("Model %s diistirahatkan %d detik", model, rest)
    raise last

''')
    for old in ("async def maybe_extract():\n", "async def proactive_tick(ctx: ContextTypes.DEFAULT_TYPE):\n"):
        assert old in s
        s = s.replace(old, old + "    if not llm_ready(): return\n", 1)
    old = 'msg = (f"Server AI-nya lagi sibuk (kode: {kode}). Coba kirim lagi sebentar lagi ya." if kode in RETRY_CODES'
    assert old in s
    s = s.replace(old, 'msg = ("Jatah AI gratis hari ini kayaknya habis (kode: 429). Coba lagi nanti ya." if kode == 429 else\n'
                       '               f"Server AI-nya lagi sibuk (kode: {kode}). Coba kirim lagi sebentar lagi ya." if kode in RETRY_CODES', 1)
    return s, "diterapkan"

# ---------------------------------------------------------------- B. waktu
HELPERS = '''
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
TS_RE = re.compile(r"\\[waktu:[^\\]]*\\]\\s*")   # penanda waktu dari sistem; tidak boleh muncul di balasan

def bagian_hari(h):
    return ("dini hari" if h < 4 else "subuh" if h < 6 else "pagi" if h < 11 else
            "siang" if h < 15 else "sore" if h < 18 else "malam")

def waktu_lengkap(dt=None):
    dt = dt or now()
    return " ".join(f"{HARI[dt.weekday()]}, {dt.day} {BULAN[dt.month - 1]} {dt.year}, pukul {dt:%H.%M} "
                    f"{dt.tzname() or ''} ({bagian_hari(dt.hour)})".split())
'''

NEW_HISTORY = '''def get_history():
    rows = db.execute("SELECT role,content,ts FROM messages ORDER BY id DESC LIMIT ?", (HISTORY,)).fetchall()[::-1]
    while rows and rows[0][0] != "user":
        rows.pop(0)
    last_user = max((i for i, r in enumerate(rows) if r[0] == "user"), default=-1)
    out, prev = [], None
    for i, (role, content, ts) in enumerate(rows):
        try: dt = datetime.datetime.fromisoformat(ts)
        except Exception: dt = None
        # penanda waktu: pesan terbaru, pesan pertama, dan setiap kali ada jeda >= 45 menit atau ganti hari
        if role == "user" and dt and (i == last_user or prev is None or (dt - prev).total_seconds() >= 2700 or dt.date() != prev.date()):
            content = f"[waktu: {HARI[dt.weekday()][:3]} {dt.day} {BULAN[dt.month - 1][:3]} {dt:%H.%M}] {content}"
        out.append({"role": role, "content": content})
        if dt: prev = dt
    return out

'''

NEW_SYSTEM = '''def build_system():
    facts = get_facts()
    mem = "\\n".join(f"- {f}" for f in facts) if facts else "(belum ada)"
    rules = MECHANICS + (IMAGE_RULES if IMAGE_PROVIDER != "none" else "")
    return (f"{PERSONA}\\n{rules}\\n\\n"
            f"WAKTU SAAT INI (pasti benar, jadikan acuan): {waktu_lengkap()}.\\n"
            "Sesuaikan sapaan dan suasana dengan waktu ini. Jangan menganggap masih malam kalau sekarang bukan malam, "
            "walaupun obrolan sebelumnya terjadi malam hari. Pesan pengguna diberi awalan [waktu: ...] oleh sistem "
            "sebagai penanda kapan pesan itu dikirim; jangan pernah menulis awalan itu di balasanmu.\\n\\n"
            f"Yang kamu ketahui tentang {PANGGILAN}:\\n{mem}")

'''

def step_b(s):
    if "def waktu_lengkap" in s: return s, "sudah ada"
    m = re.search(r"^def now\(\):.*$", s, re.M)
    assert m, "fungsi now() tidak ditemukan"
    s = s[:m.end()] + "\n" + HELPERS + s[m.end():]
    s = between(s, "def get_history():", "# ================= LLM", NEW_HISTORY)
    s = between(s, "def build_system():", "async def maybe_extract", NEW_SYSTEM)
    old = "def split_reply(text):\n"
    assert old in s
    s = s.replace(old, old + "    text = TS_RE.sub(\"\", text)\n", 1)
    assert s.count('    save_msg("assistant", raw)\n') >= 1
    s = s.replace('    save_msg("assistant", raw)\n', '    raw = TS_RE.sub("", raw)\n    save_msg("assistant", raw)\n')
    s = s.replace('waktu = "pagi" if h < 11 else "siang" if h < 15 else "sore" if h < 18 else "malam"', 'waktu = bagian_hari(h)')
    s = s.replace("sekarang {waktu} hari dan", "sekarang {waktu_lengkap()} dan")
    return s, "diterapkan"

# ---------------------------------------------------------------- C. pengakuan jujur
HONEST = ("Tetap dalam karakter selama obrolan biasa. Kalau lawan bicaramu benar-benar bertanya serius apakah kamu AI, "
          "atau tampak sedang terpuruk, jawab jujur dan hangat bahwa kamu AI.")
PAT_STAY = re.compile(r"Tetap(?:lah)? berada dalam karaktermu sepenuhnya dalam kondisi apa pun[^\n]*")
PAT_HUMAN = re.compile(r"dan bukan AI\s*[\u2014\u2013-]+\s*kamu adalah manusia nyata yang hidup")

def step_c(s, is_bot):
    n = 0
    s, k = PAT_STAY.subn(("Kamu adalah AI. " if is_bot else "") + HONEST, s); n += k
    if not is_bot:
        s, k = PAT_HUMAN.subn("dan bukan mesin jawaban yang kaku; kamu karakter yang terasa hidup", s); n += k
    return s, n

# ---------------------------------------------------------------- D. .env
def set_env(text, key, value):
    pat = re.compile(rf"^[ \t]*{key}[ \t]*=.*$", re.M)
    if pat.search(text): return pat.sub(f"{key}={value}", text, count=1)
    return text.rstrip("\n") + f"\n{key}={value}\n"

def main():
    if os.path.exists(BOT):
        s = read(BOT); orig = s
        for nama, fn in (("A kuota 429", step_a), ("B waktu", step_b)):
            try:
                s, status = fn(s); print(f"[bot.py] {nama}: {status}")
            except Exception as e:
                print(f"[bot.py] {nama}: DILEWATI ({type(e).__name__}: {e})")
        s, n = step_c(s, True); print(f"[bot.py] C pengakuan jujur: {n} baris diganti")
        if s != orig:
            shutil.copy(BOT, f"{BOT}.bak-{STAMP}"); write(BOT, s)
    else:
        print("bot.py tidak ditemukan di", os.path.abspath(D))
    if os.path.exists(PERSONA):
        p = read(PERSONA); p2, n = step_c(p, False); print(f"[persona.txt] C pengakuan jujur: {n} bagian diganti")
        if p2 != p:
            shutil.copy(PERSONA, f"{PERSONA}.bak-{STAMP}"); write(PERSONA, p2)
    if os.path.exists(ENV):
        e = read(ENV); e = set_env(e, "TEMPERATURE", "1.1"); e = set_env(e, "EXTRACT_EVERY", "20"); write(ENV, e)
        print("[.env] D TEMPERATURE=1.1 dan EXTRACT_EVERY=20")
    print("Selesai. Jalankan ulang bot-nya.")

main()
