"""tambah_suara.py: VOICE NOTE dua arah. Kamu kirim voice note -> Luna mendengar (STT) lalu membalas dengan voice note (TTS).
Letakkan di folder yang sama dengan bot.py (dan .env, requirements.txt), jalankan:  python tambah_suara.py
lalu pasang paket suara:  pip install edge-tts   (restart bot setelahnya). Cadangan bot.py: bot.py.bak-<tanggal>.

Catatan: bot Telegram TIDAK bisa menelepon atau menerima panggilan suara; yang bisa adalah voice note bolak-balik.

Pengaturan .env (nilai bawaan):
  VOICE_REPLY=auto      auto = bales suara hanya kalau kamu baru kirim voice note | always | never   (atau ketik /suara auto|on|off)
  STT_PROVIDER=gemini   gemini (pakai kunci Gemini) | openai (Groq/OpenAI Whisper: isi STT_BASE_URL, STT_API_KEY) | none
  TTS_PROVIDER=edge     edge (gratis, perlu pip install edge-tts) | gemini (perlu ffmpeg) | openai (berbayar) | none
  TTS_VOICE=id-ID-GadisNeural   (cowok: id-ID-ArdiNeural)    TTS_RATE=+0%
Perintah: /suara (status)  /suara tes  /suara auto|on|off"""
import os, re, shutil, sys, time

D = sys.argv[1] if len(sys.argv) > 1 else "."
BOT, ENV, REQ = (os.path.join(D, f) for f in ("bot.py", ".env", "requirements.txt"))
STAMP = time.strftime("%Y%m%d-%H%M")

BLOCK = r'''# ================= suara (voice note) =================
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

async def tts_edge(text):
    import edge_tts
    buf = bytearray()
    async for ch in edge_tts.Communicate(text, TTS_VOICE, rate=TTS_RATE).stream():
        if ch["type"] == "audio": buf += ch["data"]
    return bytes(buf) or None            # mp3

async def tts_gemini(text):
    model = TTS_MODEL or "gemini-2.5-flash-preview-tts"
    r = await http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": TTS_API_KEY, "content-type": "application/json"},
        json={"contents": [{"parts": [{"text": text}]}], "generationConfig": {"responseModalities": ["AUDIO"],
              "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": _voice_name("Kore")}}}}}, timeout=120)
    _check(r)
    for c in r.json().get("candidates", []):
        for p in c.get("content", {}).get("parts", []):
            d = p.get("inlineData") or p.get("inline_data")
            if d:   # Gemini mengirim PCM mentah 24 kHz; diubah ke mp3 supaya bisa jadi voice note
                return await ffmpeg(base64.b64decode(d["data"]), "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "pipe:0", "-f", "mp3", "pipe:1")

async def tts_openai(text):
    r = await http.post(f"{TTS_BASE_URL}/audio/speech", headers={"authorization": "Bearer " + TTS_API_KEY},
        json={"model": TTS_MODEL or "tts-1", "voice": _voice_name("nova"), "input": text, "response_format": "mp3"}, timeout=120)
    _check(r)
    return r.content or None

async def synth(text):
    fn = {"edge": tts_edge, "gemini": tts_gemini, "openai": tts_openai}.get(TTS_PROVIDER)
    if not fn: return None
    try:
        return await asyncio.wait_for(fn(text), timeout=60)
    except Exception as e:
        logging.warning("TTS gagal: %s %s", type(e).__name__, e)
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
    save_msg("user", text)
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

'''

def set_default(text, key, value):
    if re.search(rf"^[ \t]*{key}[ \t]*=", text, re.M): return text, False
    return text.rstrip("\n") + f"\n{key}={value}\n", True

def main():
    s = open(BOT, encoding="utf-8").read()
    if "def on_voice" in s:
        print("[bot.py] fitur suara sudah terpasang, dilewati")
    else:
        old_deliver = "    if parts: await send_bubbles(bot, chat_id, parts)\n"
        old_text = '    save_msg("user", update.message.text)\n    set_meta("awaiting", "0")\n'
        old_reg = "    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))"
        needed = [old_deliver, old_text, old_reg]
        for o in needed:
            if s.count(o) != 1:
                sys.exit(f"Dibatalkan, bagian ini tidak ditemukan persis satu kali di bot.py:\n  {o.strip()[:80]}\nTidak ada yang diubah.")
        if len(re.findall(r"await asyncio\.sleep\(DEBOUNCE\)", s)) != 1 or "def typing" not in s or "def tg(" not in s or "# ================= perintah" not in s:
            sys.exit("Dibatalkan: kerangka bot.py tidak dikenali (respond/typing/tg). Tidak ada yang diubah.")
        s = s.replace(old_deliver, "    if parts and voice_wanted() and await send_voice_reply(bot, chat_id, parts):\n        parts = []\n" + old_deliver, 1)
        s = s.replace(old_text, old_text + '    set_meta("last_voice_ts", "0")   # pesan teks: balasan kembali ke teks (mode auto)\n', 1)
        s = s.replace(old_reg, '    app.add_handler(CommandHandler("suara", cmd_suara))\n'
                               '    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice))\n' + old_reg, 1)
        s = re.sub(r"await asyncio\.sleep\(DEBOUNCE\)", "await asyncio.sleep(_debounce())", s, count=1)
        k = s.index("# ================= perintah"); s = s[:k] + BLOCK + s[k:]
        compile(s, BOT, "exec")
        shutil.copy(BOT, f"{BOT}.bak-{STAMP}"); open(BOT, "w", encoding="utf-8").write(s)
        print("[bot.py] fitur suara terpasang")
    if os.path.exists(ENV):
        e = open(ENV, encoding="utf-8").read(); add = []
        for k, v in (("VOICE_REPLY", "auto"), ("STT_PROVIDER", "gemini"), ("TTS_PROVIDER", "edge"), ("TTS_VOICE", "id-ID-GadisNeural")):
            e, ok = set_default(e, k, v)
            if ok: add.append(k)
        if add: open(ENV, "w", encoding="utf-8").write(e); print("[.env] ditambah:", ", ".join(add))
    if os.path.exists(REQ):
        r = open(REQ, encoding="utf-8").read()
        if "edge-tts" not in r: open(REQ, "w", encoding="utf-8").write(r.rstrip("\n") + "\nedge-tts\n"); print("[requirements.txt] ditambah: edge-tts")
    print("Selesai. Pasang paket suara:  pip install edge-tts   lalu restart bot dan ketik /suara tes")

main()
