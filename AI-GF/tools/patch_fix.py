"""Patch kecil untuk bot.py milikmu: menangani kuota harian Gemini (429) dengan benar.
Hanya menyentuh bagian koneksi ke API, tidak mengubah persona, filter, atau pengaturan lain.
Pakai:  python patch_fix.py            (atau: python patch_fix.py path/ke/bot.py)
Cadangan otomatis disimpan sebagai bot.py.bak"""
import re, sys, shutil

path = sys.argv[1] if len(sys.argv) > 1 else "bot.py"
s = open(path, encoding="utf-8").read()
if "def llm_ready" in s:
    sys.exit("Sudah ter-patch, tidak ada yang diubah.")

def between(text, start, end, new):
    a = text.index(start); b = text.index(end, a)
    return text[:a] + new + text[b:]

# 1) ApiError + _check: baca lamanya jeda dari respons 429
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

# 2) llm(): kuota habis -> model diistirahatkan sampai reset, tanpa coba-ulang sia-sia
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

# 3) jangan buang jatah untuk tugas sampingan saat semua model istirahat
old = "async def maybe_extract():\n"
assert old in s; s = s.replace(old, old + "    if not llm_ready(): return\n", 1)
old = "async def proactive_tick(ctx: ContextTypes.DEFAULT_TYPE):\n"
assert old in s; s = s.replace(old, old + "    if not llm_ready(): return\n", 1)

# 4) pesan error yang jelas untuk kuota habis
old = 'msg = (f"Server AI-nya lagi sibuk (kode: {kode}). Coba kirim lagi sebentar lagi ya." if kode in RETRY_CODES'
assert old in s
s = s.replace(old, 'msg = ("Jatah AI gratis hari ini kayaknya habis (kode: 429). Coba lagi nanti ya." if kode == 429 else\n'
                   '               f"Server AI-nya lagi sibuk (kode: {kode}). Coba kirim lagi sebentar lagi ya." if kode in RETRY_CODES', 1)

shutil.copy(path, path + ".bak")
open(path, "w", encoding="utf-8").write(s)
print("Selesai. Cadangan:", path + ".bak")
