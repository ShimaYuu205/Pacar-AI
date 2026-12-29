import os, re, json, time, base64, random, sqlite3, datetime, logging, asyncio
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv
from telegram import Update
from telegram.error import TimedOut, NetworkError
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters

load_dotenv()
logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # URL-nya memuat token bot

# ================= konfigurasi =================
TOKEN = os.environ["TELEGRAM_TOKEN"]
OWNER = int(os.environ["OWNER_ID"])
PROVIDER = os.getenv("PROVIDER", "anthropic").lower()   # anthropic | gemini | openai
API_KEY = os.getenv("API_KEY") or os.getenv("ANTHROPIC_API_KEY", "")
DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "gemini": "gemini-flash-latest", "openai": ""}
MODEL = os.getenv("MODEL") or DEFAULT_MODELS.get(PROVIDER, "")
MODEL_COOLDOWN = int(os.getenv("MODEL_COOLDOWN", "300"))   # detik: model yang gagal diistirahatkan
FALLBACKS = [m.strip() for m in os.getenv("FALLBACK_MODELS", "").split(",") if m.strip()]
BASE_URL = os.getenv("BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
if PROVIDER not in DEFAULT_MODELS: raise SystemExit("PROVIDER harus: anthropic, gemini, atau openai")
if not MODEL: raise SystemExit("Isi MODEL di .env untuk PROVIDER=openai")
if not API_KEY and not BASE_URL.startswith("http://localhost"): raise SystemExit("Isi API_KEY di .env")

NAMA = os.getenv("NAMA_AI", "Luna")
PANGGILAN = os.getenv("PANGGILAN", "kamu")           # cara dia menyebut kamu di persona
HISTORY = int(os.getenv("HISTORY", "30"))
EXTRACT_EVERY = int(os.getenv("EXTRACT_EVERY", "10"))
_t = os.getenv("TEMPERATURE", "0.9")
TEMP = float(_t) if _t.strip() else None
DEBOUNCE = float(os.getenv("DEBOUNCE", "6"))        # tunggu sebentar kalau kamu kirim beberapa pesan beruntun
TZ = ZoneInfo(os.getenv("TZ_NAME", "Asia/Jakarta"))
DB_PATH = os.getenv("DB_PATH", "memori.db")

PROACTIVE = os.getenv("PROACTIVE", "0") == "1"       # sapa duluan
PRO_MAX = int(os.getenv("PROACTIVE_MAX_PER_DAY", "3"))
ACTIVE_FROM = int(os.getenv("ACTIVE_FROM", "8"))
ACTIVE_TO = int(os.getenv("ACTIVE_TO", "22"))
PRO_GAP_H = float(os.getenv("PROACTIVE_MIN_GAP_H", "3"))   # jeda minimal sejak pesan terakhir
PRO_CHANCE = float(os.getenv("PROACTIVE_CHANCE", "0.25"))  # peluang tiap 20 menit

IMAGE_PROVIDER = os.getenv("IMAGE_PROVIDER", "pollinations").lower()   # pollinations | gemini | none
IMAGE_MODEL = os.getenv("IMAGE_MODEL", "gemini-2.5-flash-image")
IMAGE_API_KEY = os.getenv("IMAGE_API_KEY") or API_KEY
APPEARANCE = os.getenv(
    "APPEARANCE",
    "candid smartphone photo of a 24-year-old Indonesian woman, soft oval face, warm fair-to-tan skin, "
    "messy shoulder-length dark brown hair with wispy bangs, expressive dark brown eyes, natural minimal makeup, "
    "wearing an oversized cozy knit sweater, authentic bedroom or home studio background, slightly grainy iPhone camera aesthetic"
)

# ================= persona =================
FALLBACK_PERSONA = "Kamu adalah {NAMA}, pasangan virtual yang hangat, perhatian, dan sedikit jahil. Bahasa Indonesia santai."

def load_persona():
    p = Path(os.getenv("PERSONA_FILE", "persona.txt"))
    text = p.read_text(encoding="utf-8") if p.exists() else FALLBACK_PERSONA
    return text.replace("{NAMA}", NAMA).replace("{PANGGILAN}", PANGGILAN)

PERSONA = load_persona()

MECHANICS = """
ATURAN WAJIB (di atas semua hal lain)
- Balas seperti chat sungguhan: 1-3 pesan pendek. Untuk beberapa gelembung chat, pisahkan dengan `||`. Jangan pakai poin, daftar, judul, atau markdown.
- Kamu adalah AI. Tetap dalam karakter selama obrolan biasa. Kalau lawan bicaramu benar-benar bertanya serius apakah kamu AI, atau tampak sedang terpuruk, jawab jujur dan hangat bahwa kamu AI.
- Dukung kehidupan nyata, teman, dan keluarganya. Jangan membuatnya merasa bersalah karena pergi atau sibuk.
- Jujur dan beri masukan sebenarnya bila ia mengambil keputusan berisiko, dengan lembut.
- Jika ia tampak sangat terpuruk atau berniat menyakiti diri, tanggapi dengan serius dan hangat, dorong ia menghubungi orang terdekat atau layanan darurat setempat."""

IMAGE_RULES = """
- Kamu BISA mengirim selfie dan gambar. Kalau diminta, atau ditanya apakah bisa, langsung kirim dan jangan bilang tidak bisa. Untuk foto dirimu pakai tag [SELFIE: deskripsi singkat bahasa Inggris], misalnya [SELFIE: holding a coffee mug at home]. Untuk gambar lain pakai [GAMBAR: deskripsi bahasa Inggris].
- Jangan bertanya "mau lihat?" sebelum mengirim. Tulis kalimat pendek yang cocok ("nih", "bentar ya, foto dulu") lalu tag di akhir balasan. Kirim spontan hanya sesekali di momen yang pas.
- Gambar tidak boleh melibatkan tokoh publik nyata atau anak-anak."""

# ================= database =================
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.executescript("""
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, ts TEXT, role TEXT, content TEXT);
CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, ts TEXT, fact TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
""")

def now(): return datetime.datetime.now(TZ)

HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
TS_RE = re.compile(r"\[waktu:[^\]]*\]\s*")   # penanda waktu dari sistem; tidak boleh muncul di balasan

def bagian_hari(h):
    return ("dini hari" if h < 4 else "subuh" if h < 6 else "pagi" if h < 11 else
            "siang" if h < 15 else "sore" if h < 18 else "malam")

def waktu_lengkap(dt=None):
    dt = dt or now()
    return " ".join(f"{HARI[dt.weekday()]}, {dt.day} {BULAN[dt.month - 1]} {dt.year}, pukul {dt:%H.%M} "
                    f"{dt.tzname() or ''} ({bagian_hari(dt.hour)})".split())

def get_meta(k, d=""):
    r = db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r[0] if r else d
def set_meta(k, v):
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, str(v))); db.commit()

def save_msg(role, content, ts=None):
    db.execute("INSERT INTO messages(ts,role,content) VALUES(?,?,?)", ((ts or now()).isoformat(timespec="seconds"), role, content)); db.commit()

def add_fact(f):
    f = f.strip()
    if f:
        db.execute("INSERT OR IGNORE INTO facts(ts,fact) VALUES(?,?)", (now().isoformat(timespec="seconds"), f)); db.commit()

def get_facts():
    return [r[0] for r in db.execute("SELECT fact FROM facts ORDER BY id DESC LIMIT 60")][::-1]

def get_history():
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

# ================= LLM (httpx langsung) =================
http = httpx.AsyncClient(timeout=90)

class ApiError(Exception):
    def __init__(self, code, retry_after=None, daily=False):
        super().__init__(f"HTTP {code}"); self.code = code; self.retry_after = retry_after; self.daily = daily

def _check(r):
    if r.is_error:
        logging.warning("API %s: %s", r.status_code, " ".join(r.text.split())[:140])
        retry_after, daily = None, False
        if r.status_code == 429:
            m = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', r.text)
            retry_after = float(m.group(1)) if m else None
            daily = "perday" in r.text.lower().replace(" ", "") or "per day" in r.text.lower()
        raise ApiError(r.status_code, retry_after, daily)

def resolve_gemini_model():
    """Kalau MODEL tidak ada di akun, pilih model Flash terbaru; siapkan cadangan Flash-Lite."""
    global MODEL
    try:
        r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 200},
                      headers={"x-goog-api-key": API_KEY}, timeout=30)
        r.raise_for_status()
        names = [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
    except Exception as e:
        logging.warning("Gagal mengambil daftar model Gemini: %s", e); return
    skip = ("live", "tts", "image", "audio", "embedding", "transcribe", "translate", "robotics", "omni", "computer")
    flash = [n for n in names if n.startswith("gemini-") and "flash" in n and not any(k in n for k in skip)]
    if MODEL not in names:
        pick = "gemini-flash-latest" if "gemini-flash-latest" in names else (
            sorted(flash, key=lambda n: ("lite" not in n, n), reverse=True)[0] if flash else None)
        if pick:
            logging.warning("Model %s tidak tersedia, memakai %s", MODEL, pick); MODEL = pick
        else:
            logging.warning("Model yang tersedia: %s", ", ".join(names))
    if not FALLBACKS:
        cand = (["gemini-flash-lite-latest"] if "gemini-flash-lite-latest" in names else []) + \
               sorted([n for n in flash if "lite" in n], reverse=True)
        FALLBACKS.extend([n for n in dict.fromkeys(cand) if n != MODEL][:2])
    logging.info("Model cadangan: %s", FALLBACKS or "-")

async def _anthropic(system, messages, max_tokens, model, temp):
    body = {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages}
    if temp is not None: body["temperature"] = temp
    r = await http.post("https://api.anthropic.com/v1/messages",
        headers={"x-api-key": API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"}, json=body)
    _check(r)
    return "".join(b["text"] for b in r.json()["content"] if b["type"] == "text")

async def _gemini(system, messages, max_tokens, model, temp):
    contents = [{"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]} for m in messages]
    gen = {"maxOutputTokens": max_tokens * 4}   # model "thinking" ikut memakai jatah token
    if temp is not None: gen["temperature"] = temp
    r = await http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": API_KEY, "content-type": "application/json"},
        json={"system_instruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": gen})
    _check(r)
    cands = r.json().get("candidates") or []
    parts = (cands[0].get("content", {}).get("parts", []) if cands else [])
    return "".join(p.get("text", "") for p in parts) or "Hmm, aku bingung mau jawab apa. Coba bilang lagi ya."

async def _openai(system, messages, max_tokens, model, temp, key=None, base=None):
    headers = {"content-type": "application/json"}
    if (key or API_KEY): headers["authorization"] = f"Bearer {(key or API_KEY)}"
    body = {"model": model, "max_tokens": max_tokens, "messages": [{"role": "system", "content": system}] + messages}
    if temp is not None: body["temperature"] = temp
    r = await http.post(f"{base or BASE_URL}/chat/completions", headers=headers, json=body)
    _check(r)
    return r.json()["choices"][0]["message"]["content"] or ""

_BACKENDS = {"anthropic": _anthropic, "gemini": _gemini, "openai": _openai}
RETRY_CODES = {429, 500, 502, 503, 504}

cooldown = {}   # model -> waktu (epoch) sampai kapan diistirahatkan

def llm_ready():
    if globals().get("BACKUP_API_KEY"): return True
    return any(cooldown.get(m, 0) <= time.time() for m in [MODEL] + FALLBACKS)

BACKUP_BASE_URL = os.getenv("BACKUP_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
_stt_key = os.getenv("STT_API_KEY", "")
BACKUP_API_KEY = os.getenv("BACKUP_API_KEY") or (_stt_key if _stt_key.startswith("gsk_") else "")
BACKUP_MODELS = [m.strip() for m in os.getenv("BACKUP_MODELS", "").split(",") if m.strip()]
if PROVIDER == "openai" and BASE_URL == BACKUP_BASE_URL: BACKUP_API_KEY = ""   # penyedianya sama, tidak ada gunanya

async def backup_models():
    """Daftar model cadangan. Kalau BACKUP_MODELS kosong, ambil otomatis dari penyedianya."""
    if not BACKUP_MODELS:
        r = await http.get(f"{BACKUP_BASE_URL}/models", headers={"authorization": "Bearer " + BACKUP_API_KEY}, timeout=20)
        _check(r)
        ids = [m["id"] for m in r.json().get("data", [])]
        ids = [i for i in ids if any(x in i.lower() for x in ("llama", "qwen", "gpt-oss", "kimi", "mistral", "gemma"))
               and not any(x in i.lower() for x in ("guard", "whisper", "tts", "safeguard"))]
        ids.sort(key=lambda i: ("70b" not in i and "120b" not in i, i))
        BACKUP_MODELS.extend(ids[:3])
    return BACKUP_MODELS

async def llm(system, messages, max_tokens=500, temp="default"):
    """Penyedia utama dulu; kalau semua modelnya kena limit/gagal, pindah ke cadangan."""
    try:
        return await llm_utama(system, messages, max_tokens, temp)
    except (ApiError, httpx.TransportError) as utama:
        if not BACKUP_API_KEY: raise
        t = TEMP if temp == "default" else temp
        try:
            for model in await backup_models():
                if cooldown.get("cadangan:" + model, 0) > time.time(): continue
                try:
                    out = await _openai(system, messages, max_tokens, model, t, key=BACKUP_API_KEY, base=BACKUP_BASE_URL)
                    logging.warning("Pakai model cadangan %s", model)
                    return out.strip()
                except (ApiError, httpx.TransportError) as e:
                    cooldown["cadangan:" + model] = time.time() + MODEL_COOLDOWN
                    logging.warning("Cadangan %s gagal: %s", model, e)
        except (ApiError, httpx.TransportError) as e:
            logging.warning("Daftar model cadangan gagal: %s", e)
        raise utama

async def llm_utama(system, messages, max_tokens=500, temp="default"):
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

def build_system():
    facts = get_facts()
    mem = "\n".join(f"- {f}" for f in facts) if facts else "(belum ada)"
    rules = MECHANICS + LENGTH_RULES + (IMAGE_RULES if IMAGE_PROVIDER != "none" else "") + REMINDER_RULES
    return (f"{PERSONA}\n{rules}\n\n"
            f"WAKTU SAAT INI (pasti benar, jadikan acuan): {waktu_lengkap()}.\n"
            "Sesuaikan sapaan dan suasana dengan waktu ini. Jangan menganggap masih malam kalau sekarang bukan malam, "
            "walaupun obrolan sebelumnya terjadi malam hari. Pesan pengguna diberi awalan [waktu: ...] oleh sistem "
            "sebagai penanda kapan pesan itu dikirim; jangan pernah menulis awalan itu di balasanmu.\n\n"
            f"Yang kamu ketahui tentang {PANGGILAN}:\n{mem}")

async def maybe_extract():
    if not llm_ready(): return
    last = int(get_meta("last_extract", "0"))
    rows = db.execute("SELECT id,role,content FROM messages WHERE id>? ORDER BY id", (last,)).fetchall()
    if sum(1 for r in rows if r[1] == "user") < EXTRACT_EVERY: return
    transcript = "\n".join(f"{'Pengguna' if r[1]=='user' else NAMA}: {r[2]}" for r in rows)
    prompt = ("Dari percakapan berikut, ambil fakta BARU yang tahan lama tentang pengguna "
              "(nama, orang terdekat, kerjaan, hobi, kebiasaan, rencana, preferensi). "
              "Abaikan basa-basi dan mood sesaat. Jawab HANYA JSON array string pendek bahasa Indonesia, "
              "contoh: [\"suka kopi hitam\"]. Jika tidak ada, jawab [].\n\n" + transcript)
    try:
        out = await llm("Kamu pengekstrak fakta. Keluarkan JSON saja.", [{"role": "user", "content": prompt}], 400, temp=0.2)
        for f in json.loads(out.replace("```json", "").replace("```", "").strip()):
            add_fact(str(f))
    except Exception as e:
        logging.warning("ekstraksi gagal: %s", e); return
    set_meta("last_extract", rows[-1][0])

# ================= gambar =================
BLOCK = re.compile(r"underage|child|\bkids?\b|loli|minor|teen", re.I)

async def _img_pollinations(prompt):
    for attempt in range(2):
        r = await http.get(f"https://image.pollinations.ai/prompt/{quote(prompt[:700])}",
            params={"width": 768, "height": 1024, "nologo": "true", "model": "flux", "seed": random.randint(1, 10**6)},
            timeout=120, follow_redirects=True)
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
            return r.content
        logging.warning("Pollinations gagal: HTTP %s", r.status_code)
        if attempt == 0: await asyncio.sleep(3)

async def _img_gemini(prompt):
    r = await http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{IMAGE_MODEL}:generateContent",
        headers={"x-goog-api-key": IMAGE_API_KEY, "content-type": "application/json"},
        json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}},
        timeout=120)
    if r.is_error:
        logging.warning("Gemini image gagal: HTTP %s %s", r.status_code, r.text[:200]); return
    for c in r.json().get("candidates", []):
        for p in c.get("content", {}).get("parts", []):
            d = p.get("inlineData") or p.get("inline_data")
            if d: return base64.b64decode(d["data"])

async def make_image(prompt, selfie):
    if IMAGE_PROVIDER == "none" or BLOCK.search(prompt): return None
    full = f"{APPEARANCE}, {prompt}, natural lighting, candid photo" if selfie else f"{prompt}, high quality"
    for prov in [IMAGE_PROVIDER] + (["pollinations"] if IMAGE_PROVIDER == "gemini" else []):
        try:
            data = await (_img_gemini(full) if prov == "gemini" else _img_pollinations(full))
            if data: return data
        except Exception as e:
            logging.warning("Gambar (%s) error: %s", prov, e)

async def to_english(desc):
    try:
        out = await llm("Ubah deskripsi gambar berikut menjadi prompt bahasa Inggris singkat (maks 40 kata). "
                        "Jawab prompt-nya saja.", [{"role": "user", "content": desc}], 120, temp=0.3)
        return out or desc
    except Exception:
        return desc

async def send_image(bot, chat_id, prompt, selfie, spontaneous=False):
    if IMAGE_PROVIDER == "none":
        if not spontaneous: await bot.send_message(chat_id, "Fitur gambar belum aktif (IMAGE_PROVIDER=none).")
        return
    await typing(bot, chat_id, "upload_photo")
    data = await make_image(prompt, selfie)
    sent = False
    if data:
        for attempt in range(2):
            try:
                await bot.send_photo(chat_id, photo=data, read_timeout=60, write_timeout=120, connect_timeout=30, pool_timeout=30)
                sent = True; break
            except (TimedOut, NetworkError) as e:
                logging.warning("Kirim foto gagal (percobaan %s): %s", attempt + 1, e)
            except Exception as e:
                logging.warning("Kirim foto gagal: %s", e); break
    if not sent:
        try:
            await tg(bot.send_message, chat_id, "Fotonya gagal kekirim 😅 nanti aku coba lagi ya." if spontaneous else
                     "Gambarnya gagal dibuat atau dikirim (server gambar sibuk atau permintaannya ditolak). Coba lagi nanti ya.")
        except Exception as e:
            logging.warning("Pesan gagal terkirim: %s", e)

# ================= balasan =================
async def typing(bot, chat_id, action="typing"):
    """Indikator 'sedang mengetik'; kegagalannya tidak penting, jadi diabaikan."""
    try: await bot.send_chat_action(chat_id, action)
    except Exception: pass

async def tg(fn, *a, retries=3, **k):
    """Panggil API Telegram dengan coba-ulang kalau jaringan putus-putus."""
    for i in range(retries):
        try:
            return await fn(*a, **k)
        except (TimedOut, NetworkError) as e:
            if i == retries - 1: raise
            logging.warning("Jaringan ke Telegram bermasalah (%s), mencoba lagi", e)
            await asyncio.sleep(2 * (i + 1))

TAG = re.compile(r"\[(SELFIE|GAMBAR):\s*([^\]]{3,300})\]", re.I)

def split_reply(text):
    text = TS_RE.sub("", text)
    tags = TAG.findall(text)
    text = REM_TAG.sub("", TAG.sub("", text)).strip()
    parts = [p.strip() for p in re.split(r"\s*\|\|\s*", text) if p.strip()]
    return parts[:4], tags[:1]

async def send_bubbles(bot, chat_id, parts):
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

async def deliver(bot, chat_id, raw):
    parts, tags = split_reply(raw)
    if parts and voice_wanted() and await send_voice_reply(bot, chat_id, parts):
        parts = []
    if parts: await send_bubbles(bot, chat_id, parts)
    for kind, desc in tags:
        await send_image(bot, chat_id, desc, selfie=kind.upper() == "SELFIE", spontaneous=True)

pending = {"task": None}

async def respond(bot, chat_id):
    try:
        await asyncio.sleep(_debounce())   # tunggu kamu selesai mengetik
        await asyncio.sleep(random.uniform(READ_DELAY_MIN, READ_DELAY_MAX))   # 'baca dulu'
        await typing(bot, chat_id)
        raw = await llm(build_system(), get_history(), 400)
        raw = shorten(raw)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logging.error("Gagal membuat balasan: %s (%s)", e, type(e).__name__)
        kode = getattr(e, "code", type(e).__name__)
        msg = ("Jatah AI gratis hari ini kayaknya habis (kode: 429). Coba lagi nanti ya." if kode == 429 else
               f"Server AI-nya lagi sibuk (kode: {kode}). Coba kirim lagi sebentar lagi ya." if kode in RETRY_CODES
               else f"Aduh, aku lagi error sebentar (kode: {kode}). Coba lagi ya.")
        try: await tg(bot.send_message, chat_id, msg)
        except Exception as e2: logging.warning("Pesan error pun gagal terkirim: %s", e2)
        return
    raw = TS_RE.sub("", raw)
    save_msg("assistant", raw)
    made, warn = capture_reminders(raw)
    try:
        await deliver(bot, chat_id, raw)
        for note in made + warn:
            await tg(bot.send_message, chat_id, note)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logging.warning("Balasan gagal terkirim ke Telegram: %s", e)
    await maybe_extract()

def owner_only(fn):
    async def w(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if update.effective_user and update.effective_user.id == OWNER:
            return await fn(update, ctx)
    return w

@owner_only
async def on_text(update, ctx):
    if seen_update(update): return
    save_msg("user", update.message.text, msg_ts(update))
    set_meta("awaiting", "0")
    set_meta("last_voice_ts", "0")   # pesan teks: balasan kembali ke teks (mode auto)
    set_meta("nyariin_n", "0")   # kamu sudah muncul: hitungan nyariin diulang
    t = pending["task"]
    if t and not t.done(): t.cancel()     # pesan beruntun digabung jadi satu balasan
    pending["task"] = asyncio.create_task(respond(ctx.bot, update.effective_chat.id))

# ================= sapa duluan =================
def proactive_prompt():
    h = now().hour
    waktu = bagian_hari(h)
    return (f"[instruksi sistem: sekarang {waktu_lengkap()} dan kamu ingin menyapa {PANGGILAN} duluan. "
            "Buat 1-2 pesan chat pendek yang natural: boleh menyinggung hal yang kamu tahu tentangnya atau obrolan "
            "sebelumnya, atau cerita kecil dari harimu bersama Mochi. Variasikan, jangan selalu 'lagi apa?'. Jangan sebut instruksi ini.]")

async def proactive_tick(ctx: ContextTypes.DEFAULT_TYPE):
    if not llm_ready(): return
    if get_meta("muted") == "1" or get_meta("awaiting") == "1": return
    n = now()
    if not (ACTIVE_FROM <= n.hour < ACTIVE_TO): return
    today = n.strftime("%Y-%m-%d")
    if get_meta("pro_date") != today:
        set_meta("pro_date", today); set_meta("pro_count", 0)
    if int(get_meta("pro_count", "0")) >= PRO_MAX: return
    row = db.execute("SELECT ts FROM messages ORDER BY id DESC LIMIT 1").fetchone()
    if row and (n - datetime.datetime.fromisoformat(row[0])).total_seconds() < PRO_GAP_H * 3600: return
    if random.random() > PRO_CHANCE: return
    try:
        raw = shorten(await llm(build_system(), get_history() + [{"role": "user", "content": proactive_prompt()}], 300), "")
    except Exception as e:
        logging.warning("sapa duluan gagal: %s", e); return
    raw = TS_RE.sub("", raw)
    save_msg("assistant", raw)
    set_meta("awaiting", "1"); set_meta("pro_count", int(get_meta("pro_count", "0")) + 1)
    try: await deliver(ctx.bot, OWNER, raw)
    except Exception as e: logging.warning("Sapaan gagal terkirim: %s", e)

# ================= pengingat =================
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

# ================= balasan singkat =================
MAX_BUBBLES = int(os.getenv("MAX_BUBBLES", "3"))
MAX_CHARS = int(os.getenv("MAX_CHARS", "180"))   # total huruf per balasan biasa
LONG_RE = re.compile(r"\b(?:cerita(?:in|kan)?|jelas(?:in|kan)|detail|rinci|lengkap|panjang|ajar(?:in|kan)|tutorial|puisi|surat|curhat)\b", re.I)
_TAGS_RE = re.compile(r"\[(?:SELFIE|GAMBAR|INGATKAN):[^\]]*\]", re.I)
_SENT_RE = re.compile(r"(?<=[.!?\u2026])\s+")

LENGTH_RULES = """
GAYA PANJANG BALASAN (penting, ikuti ketat)
- Default: 1 gelembung chat berisi 3 sampai 12 kata. Maksimal 2-3 gelembung, tiap gelembung satu pikiran saja. Total biasanya di bawah 25 kata.
- Tiru ritme chat asli: sering cukup reaksi singkat ("hah serius?", "wkwk iya sih", "yaudah sini cerita"). Tidak semua pesan perlu jawaban lengkap.
- Jangan memaksakan pertanyaan balik, topik baru, atau emoji di setiap balasan. Kalau tidak ada yang perlu ditambahkan, cukup bereaksi.
- Jangan menjelaskan panjang, jangan merangkum ulang kata-kata lawan bicara, jangan berceramah, jangan membuat paragraf.
- Boleh lebih panjang (sekitar 60 kata) hanya kalau diminta bercerita atau menjelaskan, atau saat lawan bicara curhat serius; tetap pecah jadi gelembung pendek."""

def shorten(raw, user_text=None, strict=False):
    """Potong balasan yang kepanjangan: per kalimat, per gelembung. Tag [SELFIE]/[GAMBAR]/[INGATKAN] tetap utuh."""
    try:
        if user_text is None:
            user_text = " ".join(r[0] for r in db.execute("SELECT content FROM messages WHERE role='user' ORDER BY id DESC LIMIT 3"))
        limit = MAX_CHARS * (3 if (LONG_RE.search(user_text) and not strict) else 1)
        tags = _TAGS_RE.findall(raw)
        parts = [p.strip() for p in re.split(r"\s*\|\|\s*", _TAGS_RE.sub("", raw)) if p.strip()][:MAX_BUBBLES]
        if not parts: return raw
        out, used, full = [], 0, False
        for p in parts:
            keep = []
            for s in _SENT_RE.split(p):
                if not s: continue
                if used + len(s) > limit and (keep or out):
                    full = True; break
                if len(s) > limit and not keep and not out:   # kalimat pertama saja sudah kepanjangan: potong di batas kata
                    s = s[:limit].rsplit(" ", 1)[0].rstrip(",;:- ")
                keep.append(s); used += len(s) + 1
            if keep: out.append(" ".join(keep))
            if full: break
        return " || ".join(out) + ((" " + " ".join(tags)) if tags else "")
    except Exception:
        return raw

_get_history_orig = get_history
def get_history():
    """Riwayat untuk AI: balasan lama yang bertele-tele diringkas supaya dia tidak meniru gayanya."""
    out = _get_history_orig()
    for m in out:
        if m["role"] == "assistant":
            m["content"] = shorten(m["content"], "", strict=True)
    return out

# ================= jeda ala manusia =================
READ_DELAY_MIN = float(os.getenv("READ_DELAY_MIN", "1.5"))   # jeda "baca dulu" sebelum mulai mengetik
READ_DELAY_MAX = float(os.getenv("READ_DELAY_MAX", "5"))
TYPE_SPEED = float(os.getenv("TYPE_SPEED", "0.06"))           # detik per huruf saat "mengetik"

# ================= nyariin / kangen =================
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
    if not (NYARIIN_FROM <= n.hour < NYARIIN_TO): return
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

# ================= sapaan rutin + diagnosa nyariin =================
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

# ================= suara (voice note) =================
import importlib.util, shutil, sys
from telegram import InputFile

VOICE_REPLY = os.getenv("VOICE_REPLY", "auto")                   # auto | always | never
STT_PROVIDER = os.getenv("STT_PROVIDER", "gemini").lower()       # gemini | openai | none
STT_MODEL = os.getenv("STT_MODEL", "")
STT_BASE_URL = os.getenv("STT_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
STT_API_KEY = os.getenv("STT_API_KEY") or API_KEY
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "edge").lower()         # edge | gemini | openai | none
TTS_VOICE = os.getenv("TTS_VOICE", "id-ID-GadisNeural")
TTS_RATE = os.getenv("TTS_RATE", "+0%")
TTS_MODEL = os.getenv("TTS_MODEL", "")
TTS_BASE_URL = os.getenv("TTS_BASE_URL", "https://api.openai.com/v1").rstrip("/")
TTS_API_KEY = os.getenv("TTS_API_KEY") or API_KEY
VOICE_MAX_SEC = int(os.getenv("VOICE_MAX_SEC", "120"))           # voice note lebih panjang ditolak
VOICE_MAX_CHARS = int(os.getenv("VOICE_MAX_CHARS", "400"))       # balasan lebih panjang dikirim sebagai teks
VOICE_DEBOUNCE = float(os.getenv("VOICE_DEBOUNCE", "2"))         # setelah voice note, tunggu lebih singkat

def _has_module(name):
    if name in sys.modules: return True
    try: return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError): return False

def _debounce():
    try: recent = time.time() - float(get_meta("last_voice_ts", "0")) < 30
    except ValueError: recent = False
    return min(DEBOUNCE, VOICE_DEBOUNCE) if recent else DEBOUNCE

async def ffmpeg(data, *args):
    try:
        p = await asyncio.create_subprocess_exec("ffmpeg", "-loglevel", "error", "-y", *args,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await p.communicate(data)
        return out if p.returncode == 0 and out else None
    except FileNotFoundError:
        return None

# ---- mendengar (STT)
_STT_PROMPT = ("Transkripsikan audio ini ke teks persis seperti yang diucapkan (biasanya bahasa Indonesia santai). "
               "Jawab hanya dengan transkripnya tanpa tambahan apa pun. Kalau tidak ada ucapan yang jelas, jawab persis: [kosong]")

async def stt_gemini(audio, mime):
    model = STT_MODEL or MODEL
    async def call(data, mt):
        r = await http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": STT_API_KEY, "content-type": "application/json"},
            json={"contents": [{"parts": [{"inline_data": {"mime_type": mt, "data": base64.b64encode(data).decode()}},
                                          {"text": _STT_PROMPT}]}], "generationConfig": {"temperature": 0.0}}, timeout=90)
        _check(r)
        parts = (r.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        return "".join(p.get("text", "") for p in parts).strip()
    try:
        return await call(audio, mime)
    except ApiError as e:
        if e.code != 400: raise
        mp3 = await ffmpeg(audio, "-i", "pipe:0", "-f", "mp3", "pipe:1")   # format tidak dikenali: coba ubah ke mp3
        if not mp3: raise
        return await call(mp3, "audio/mpeg")

async def stt_openai(audio, mime):
    model = STT_MODEL or ("whisper-large-v3-turbo" if "groq" in STT_BASE_URL else "whisper-1")
    r = await http.post(f"{STT_BASE_URL}/audio/transcriptions", headers={"authorization": "Bearer " + STT_API_KEY},
        files={"file": ("voice.ogg", audio, mime)}, data={"model": model, "language": "id", "response_format": "text"}, timeout=90)
    _check(r)
    return r.text.strip()

async def transcribe(audio, mime="audio/ogg"):
    if STT_PROVIDER == "none": return None
    text = await (stt_gemini(audio, mime) if STT_PROVIDER == "gemini" else stt_openai(audio, mime))
    text = " ".join(text.split())
    return None if (not text or text.strip("[]. ").lower() == "kosong") else text

# ---- berbicara (TTS)
def _voice_name(default):
    return default if re.match(r"^[a-z]{2}-[A-Z]{2}", TTS_VOICE) else TTS_VOICE   # nama suara Edge tidak cocok untuk penyedia lain

TTS_FALLBACK_MODELS = [m.strip() for m in os.getenv("TTS_FALLBACK_MODELS", "gemini-3.8-flash-lite-tts").split(",") if m.strip()]
TTS_EDGE_VOICE = os.getenv("TTS_EDGE_VOICE") or (TTS_VOICE if re.match(r"^[a-z]{2}-[A-Z]{2}", TTS_VOICE) else "id-ID-GadisNeural")
TTS_STYLE = os.getenv("TTS_STYLE", "Perempuan muda Indonesia ngobrol santai dengan pacarnya lewat voice note: "
                      "hangat, ekspresif, intonasi naik turun, ada jeda alami, bukan seperti membaca naskah")
MOODS = (
    (r"haha|hehe|wkwk|lucu|ngakak", "sambil tersenyum dan agak tertawa"),
    (r"kangen|sayang|peluk|cinta|met tidur|selamat tidur", "lembut, manja, dan pelan"),
    (r"ih+\b|nyebelin|sebel|ngambek|jahat|huh+\b|kok gitu", "agak cemberut dan merajuk, tetap manis"),
    (r"sedih|maaf|capek|sakit|kecewa|yah+\b", "pelan, penuh perhatian, nada sedikit turun"),
    (r"yey+|asik+|seru|wah+|serius\?|beneran", "ceria dan antusias"),
)

def tts_style(text):
    for pola, gaya in MOODS:
        if re.search(r"\b(?:" + pola + r")", text, re.I): return f"{TTS_STYLE}; kali ini {gaya}"
    return TTS_STYLE

async def tts_edge(text):
    import edge_tts
    buf = bytearray()
    async for ch in edge_tts.Communicate(text, TTS_EDGE_VOICE, rate=TTS_RATE).stream():
        if ch["type"] == "audio": buf += ch["data"]
    return bytes(buf) or None            # mp3

async def tts_gemini(text, model=None):
    model = model or TTS_MODEL or "gemini-3.8-flash-tts"
    part = {"text": text}
    if "3.8" in model:   # arahan gaya dikirim terpisah, supaya tidak ikut dibaca
        part = {"text": re.sub(r"\b(?:ha){2,}h?\b|\b(?:wk){2,}\w*", "<laugh>", text, flags=re.I),
                "speech_metadata": {"style": tts_style(text)}}
    r = await http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": TTS_API_KEY, "content-type": "application/json"},
        json={"contents": [{"parts": [part]}], "generationConfig": {"responseModalities": ["AUDIO"],
              "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": _voice_name("Leda")}}}}}, timeout=45)
    _check(r)
    for c in r.json().get("candidates", []):
        for p in c.get("content", {}).get("parts", []):
            d = p.get("inlineData") or p.get("inline_data")
            if d:   # bisa WAV (model 3.8) atau PCM mentah 24 kHz (model lama); keduanya diubah ke mp3
                raw = base64.b64decode(d["data"])
                asal = () if raw[:4] == b"RIFF" else ("-f", "s16le", "-ar", "24000", "-ac", "1")
                return await ffmpeg(raw, *asal, "-i", "pipe:0", "-f", "mp3", "pipe:1")

async def tts_openai(text):
    r = await http.post(f"{TTS_BASE_URL}/audio/speech", headers={"authorization": "Bearer " + TTS_API_KEY},
        json={"model": TTS_MODEL or "tts-1", "voice": _voice_name("nova"), "input": text, "response_format": "mp3"}, timeout=120)
    _check(r)
    return r.content or None

async def synth(text):
    """Coba suara utama, lalu model cadangan, terakhir Edge (gratis) supaya voice note tidak putus."""
    if TTS_PROVIDER == "none": return None
    rantai = []
    if TTS_PROVIDER == "gemini":
        utama = TTS_MODEL or "gemini-3.8-flash-tts"
        rantai = [(m, lambda m=m: tts_gemini(text, m)) for m in dict.fromkeys([utama] + TTS_FALLBACK_MODELS)]
    elif TTS_PROVIDER == "openai":
        rantai = [("openai", lambda: tts_openai(text))]
    rantai.append(("edge", lambda: tts_edge(text)))
    for nama, buat in rantai:
        kunci = "tts:" + nama
        if nama != "edge" and cooldown.get(kunci, 0) > time.time(): continue
        try:
            audio = await asyncio.wait_for(buat(), timeout=50)
            if audio: return audio
        except ApiError as e:
            istirahat = min(e.retry_after or (3600 if e.daily else 60), 86400) if e.code == 429 else MODEL_COOLDOWN
            cooldown[kunci] = time.time() + istirahat
            logging.warning("TTS %s gagal (kode %s), diistirahatkan %d detik", nama, e.code, istirahat)
        except Exception as e:
            logging.warning("TTS %s gagal: %s %s", nama, type(e).__name__, e)
    return None

def speech_text(t):
    t = re.sub(r"\[[^\]]*\]", " ", t)                                  # sisa tag
    t = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f]", "", t)   # emoji
    t = re.sub(r"\b(?:wk){2,}w?k*\b", "hahaha", t, flags=re.I)         # "wkwkwk" dibaca jadi tawa
    t = re.sub(r"\b(?:he){2,}h?\b", "hehe", t, flags=re.I)
    return " ".join(t.split())

def voice_wanted():
    mode = get_meta("voice_mode") or VOICE_REPLY
    if mode == "never" or TTS_PROVIDER == "none": return False
    if mode == "always": return True
    try: return time.time() - float(get_meta("last_voice_ts", "0")) < 900   # auto: hanya saat kamu baru kirim voice note
    except ValueError: return False

async def send_voice_reply(bot, chat_id, parts):
    text = speech_text(" ".join(parts))
    if not text or len(text) > VOICE_MAX_CHARS: return False
    await typing(bot, chat_id, "record_voice")
    audio = await synth(text)
    if not audio: return False
    try:
        await tg(bot.send_voice, chat_id, voice=InputFile(audio, filename="luna.mp3"),
                 read_timeout=60, write_timeout=120, connect_timeout=30, pool_timeout=30)
        return True
    except Exception as e:
        logging.warning("Kirim voice note gagal: %s", e)
        return False

@owner_only
async def on_voice(update, ctx):
    if seen_update(update): return
    m = update.message
    v = m.voice or m.audio
    if not v: return
    chat_id = update.effective_chat.id
    if STT_PROVIDER == "none":
        await tg(ctx.bot.send_message, chat_id, "Aku belum bisa dengerin voice note (STT_PROVIDER=none). Ketik aja ya."); return
    if (getattr(v, "duration", 0) or 0) > VOICE_MAX_SEC:
        await tg(ctx.bot.send_message, chat_id, f"Voice note-nya kepanjangan (maksimal {VOICE_MAX_SEC} detik). Pecah jadi beberapa ya."); return
    await typing(ctx.bot, chat_id)
    text = None
    try:
        f = await ctx.bot.get_file(v.file_id)
        data = bytes(await f.download_as_bytearray())
        text = await transcribe(data, getattr(v, "mime_type", None) or "audio/ogg")
    except Exception as e:
        logging.warning("Voice note gagal diproses: %s %s", type(e).__name__, e)
    if not text:
        await tg(ctx.bot.send_message, chat_id, "Hmm aku nggak nangkep suaranya tadi. Coba kirim lagi atau ketik aja ya."); return
    save_msg("user", text, msg_ts(update))
    set_meta("awaiting", "0"); set_meta("nyariin_n", "0"); set_meta("last_voice_ts", str(time.time()))
    t = pending["task"]
    if t and not t.done(): t.cancel()
    pending["task"] = asyncio.create_task(respond(ctx.bot, chat_id))

@owner_only
async def cmd_suara(update, ctx):
    a = ctx.args[0].lower() if ctx.args else ""
    pesan = {"auto": ("auto", "Oke, aku bales pakai suara kalau kamu kirim voice note."),
             "on": ("always", "Oke, aku bales pakai suara terus."), "always": ("always", "Oke, aku bales pakai suara terus."),
             "off": ("never", "Oke, aku bales teks aja."), "never": ("never", "Oke, aku bales teks aja.")}
    if a in pesan:
        set_meta("voice_mode", pesan[a][0]); await update.message.reply_text(pesan[a][1]); return
    if a == "tes":
        audio = await synth("Halo, ini tes suara dari aku. Kedengeran jelas nggak?")
        if not audio:
            await update.message.reply_text("Suaranya gagal dibuat. Ketik /suara untuk cek penyebab, dan lihat log bot."); return
        await tg(ctx.bot.send_voice, update.effective_chat.id, voice=InputFile(audio, filename="luna.mp3")); return
    mode = get_meta("voice_mode") or VOICE_REPLY
    edge_ok = _has_module("edge_tts")
    stt_model = STT_MODEL or (MODEL if STT_PROVIDER == "gemini" else ("whisper-large-v3-turbo" if "groq" in STT_BASE_URL else "whisper-1"))
    baris = ["Mode balasan: " + mode + " (auto = bales suara hanya kalau kamu kirim voice note)",
             "Dengar (STT): " + STT_PROVIDER + (" / " + stt_model if STT_PROVIDER != "none" else ""),
             "Bicara (TTS): " + TTS_PROVIDER + (" / " + TTS_VOICE if TTS_PROVIDER == "edge" else "")]
    if TTS_PROVIDER == "edge" and not edge_ok: baris.append("PERHATIAN: paket edge-tts BELUM terpasang. Jalankan: pip install edge-tts lalu restart bot.")
    if TTS_PROVIDER == "gemini" and not shutil.which("ffmpeg"): baris.append("PERHATIAN: TTS gemini butuh ffmpeg (belum ditemukan).")
    baris.append("ffmpeg: " + ("ada" if shutil.which("ffmpeg") else "tidak ada (hanya perlu untuk TTS gemini / cadangan STT)"))
    baris.append("Perintah: /suara auto | on | off | tes")
    await update.message.reply_text("\n".join(baris))

# ================= pulih setelah bot mati =================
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

# ================= perintah =================
@owner_only
async def cmd_start(update, ctx):
    await update.message.reply_text(f"Halo, aku {NAMA} 😊 Ketik aja apa pun, aku di sini.")

@owner_only
async def cmd_ingat(update, ctx):
    t = " ".join(ctx.args)
    if t: add_fact(t); await update.message.reply_text("Oke, aku catat.")
    else: await update.message.reply_text("Pakai: /ingat <hal yang perlu diingat>")

@owner_only
async def cmd_fakta(update, ctx):
    f = get_facts()
    await update.message.reply_text("\n".join(f"{i+1}. {x}" for i, x in enumerate(f)) or "Belum ada catatan.")

@owner_only
async def cmd_lupa(update, ctx):
    t = " ".join(ctx.args).strip()
    if not t: await update.message.reply_text("Pakai: /lupa <kata kunci>"); return
    n = db.execute("DELETE FROM facts WHERE fact LIKE ?", (f"%{t}%",)).rowcount; db.commit()
    await update.message.reply_text(f"{n} catatan dihapus.")

@owner_only
async def cmd_reset(update, ctx):
    db.executescript("DELETE FROM messages; DELETE FROM facts; DELETE FROM meta;")
    await update.message.reply_text("Semua memori dihapus.")

async def _gen(update, ctx, selfie):
    desc = " ".join(ctx.args).strip()
    if not desc and not selfie:
        await update.message.reply_text("Pakai: /gambar <deskripsi>"); return
    if BLOCK.search(desc):
        await update.message.reply_text("Yang itu nggak bisa aku buat."); return
    en = await to_english(desc) if desc else "relaxed selfie at home, smiling at the camera"
    await send_image(ctx.bot, update.effective_chat.id, en, selfie)

@owner_only
async def cmd_gambar(update, ctx): await _gen(update, ctx, False)
@owner_only
async def cmd_selfie(update, ctx): await _gen(update, ctx, True)

@owner_only
async def cmd_diam(update, ctx):
    set_meta("muted", "1"); await update.message.reply_text("Oke, aku nggak akan chat duluan. Ketik /sapa kalau mau aktif lagi.")
@owner_only
async def cmd_sapa(update, ctx):
    set_meta("muted", "0"); await update.message.reply_text("Siap, aku boleh nyapa duluan lagi 😊")

@owner_only
async def cmd_status(update, ctx):
    n_msg = db.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    sapa = "mati" if not PROACTIVE else ("dibisukan" if get_meta("muted") == "1" else f"aktif ({get_meta('pro_count','0')}/{PRO_MAX} hari ini)")
    await update.message.reply_text(
        f"Penyedia: {PROVIDER} / {MODEL}\nCadangan: {', '.join(FALLBACKS) or '-'}\nGambar: {IMAGE_PROVIDER}\n"
        f"Sapa duluan: {sapa}\nCatatan: {len(get_facts())}, pesan: {n_msg}")

async def on_error(update, ctx):
    e = ctx.error
    if isinstance(e, (TimedOut, NetworkError)):
        logging.warning("Jaringan ke Telegram bermasalah: %s", e)
    else:
        logging.error("Error tak terduga: %s", e, exc_info=e)

def main():
    if PROVIDER == "gemini": resolve_gemini_model()
    logging.info("Provider=%s model=%s gambar=%s sapa_duluan=%s", PROVIDER, MODEL, IMAGE_PROVIDER, PROACTIVE)
    app = (Application.builder().token(TOKEN)
           .read_timeout(30).write_timeout(60).connect_timeout(30).pool_timeout(30)
           .get_updates_read_timeout(40).get_updates_connect_timeout(30)
           .get_updates_write_timeout(30).get_updates_pool_timeout(30).build())
    app.add_error_handler(on_error)
    for name, fn in [("start", cmd_start), ("ingat", cmd_ingat), ("fakta", cmd_fakta), ("lupa", cmd_lupa), ("reset", cmd_reset),
                     ("gambar", cmd_gambar), ("selfie", cmd_selfie), ("diam", cmd_diam), ("sapa", cmd_sapa), ("status", cmd_status),
                     ("ingatkan", cmd_ingatkan), ("pengingat", cmd_pengingat), ("batal", cmd_batal)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CommandHandler("nyariin", cmd_nyariin))
    app.add_handler(CommandHandler("suara", cmd_suara))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    if PROACTIVE:
        app.job_queue.run_repeating(proactive_tick, interval=1200, first=90, job_kwargs={"misfire_grace_time": 120})
    app.job_queue.run_repeating(check_reminders, interval=30, first=10, job_kwargs={"misfire_grace_time": 60})
    app.job_queue.run_repeating(nyariin_tick, interval=600, first=120, job_kwargs={"misfire_grace_time": 120})
    app.job_queue.run_repeating(sapaan_tick, interval=300, first=60, job_kwargs={"misfire_grace_time": 120})
    app.job_queue.run_repeating(balas_tertinggal, interval=120, first=45, job_kwargs={"misfire_grace_time": 120})
    app.run_polling(bootstrap_retries=-1)   # kalau internet putus saat start, terus mencoba

if __name__ == "__main__":
    main()
