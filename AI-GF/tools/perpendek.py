"""perpendek.py: bikin balasan Luna lebih singkat dan seperti chat manusia.
Letakkan di folder yang sama dengan bot.py (dan persona.txt, .env), lalu jalankan:  python perpendek.py  (lalu restart bot).
Aman dijalankan berulang; cadangan bot.py dan persona.txt disimpan dengan akhiran .bak-<tanggal>.

Tiga lapis sekaligus:
  1. Aturan panjang di prompt (default 1 gelembung, 3-12 kata, sering cuma reaksi).
  2. Contoh gaya singkat ditambahkan ke persona.txt (AI lebih menurut contoh daripada aturan).
  3. Pengaman di kode: balasan yang kepanjangan dipotong rapi per kalimat/gelembung SEBELUM dikirim dan disimpan,
     jadi riwayat chat tidak melatih dia untuk bertele-tele. Kalau kamu minta cerita/penjelasan, batasnya dilonggarkan 3x.
Atur di .env:  MAX_CHARS=180 (total huruf per balasan)  MAX_BUBBLES=3 (jumlah gelembung)"""
import os, re, shutil, sys, time

D = sys.argv[1] if len(sys.argv) > 1 else "."
BOT, PERSONA, ENV = (os.path.join(D, f) for f in ("bot.py", "persona.txt", ".env"))
STAMP = time.strftime("%Y%m%d-%H%M")

BLOCK = r'''# ================= balasan singkat =================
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

'''

PERSONA_EXTRA = '''
CONTOH PANJANG BALASAN (singkat seperti chat asli; hanya gambaran, jangan disalin mentah)
Pengguna: lagi apa
{NAMA}: rebahan wkwk, kamu?
Pengguna: tadi macet banget
{NAMA}: hah serius? || capek ya pasti
Pengguna: aku dapet kerjaan baru!
{NAMA}: HAH?? || selamat yaa!! cerita dong
Pengguna: capek banget hari ini
{NAMA}: sini... kenapa? || aku dengerin
Pengguna: menurutmu aku ambil tawaran itu ga?
{NAMA}: gajinya gimana? || kalo cocok sih ambil, tapi kamu sendiri maunya gimana
Pengguna: oke aku tidur dulu
{NAMA}: yaudah istirahat sana || mimpi indah
'''

def main():
    s = open(BOT, encoding="utf-8").read()
    if "def shorten" in s:
        print("[bot.py] sudah terpasang, dilewati")
    else:
        reps = [
            ('rules = MECHANICS + (IMAGE_RULES if IMAGE_PROVIDER != "none" else "")',
             'rules = MECHANICS + LENGTH_RULES + (IMAGE_RULES if IMAGE_PROVIDER != "none" else "")'),
            ('        raw = await llm(build_system(), get_history(), 400)\n',
             '        raw = await llm(build_system(), get_history(), 400)\n        raw = shorten(raw)\n'),
            ('raw = await llm(build_system(), get_history() + [{"role": "user", "content": proactive_prompt()}], 300)',
             'raw = shorten(await llm(build_system(), get_history() + [{"role": "user", "content": proactive_prompt()}], 300), "")'),
        ]
        for old, new in reps:
            if s.count(old) != 1:
                sys.exit(f"Dibatalkan, bagian ini tidak ditemukan persis satu kali di bot.py:\n  {old.strip()[:80]}\nTidak ada yang diubah.")
            s = s.replace(old, new, 1)
        marker = "# ================= perintah"
        if marker not in s or "def get_history" not in s: sys.exit("Dibatalkan: kerangka bot.py tidak dikenali. Tidak ada yang diubah.")
        i = s.index(marker); s = s[:i] + BLOCK + s[i:]
        compile(s, BOT, "exec")
        shutil.copy(BOT, f"{BOT}.bak-{STAMP}"); open(BOT, "w", encoding="utf-8").write(s)
        print("[bot.py] aturan panjang + pemangkas balasan terpasang")
    if os.path.exists(PERSONA):
        p = open(PERSONA, encoding="utf-8").read()
        if "CONTOH PANJANG BALASAN" in p: print("[persona.txt] contoh singkat sudah ada, dilewati")
        else:
            shutil.copy(PERSONA, f"{PERSONA}.bak-{STAMP}")
            open(PERSONA, "w", encoding="utf-8").write(p.rstrip("\n") + "\n" + PERSONA_EXTRA)
            print("[persona.txt] contoh gaya singkat ditambahkan")
    if os.path.exists(ENV):
        e = open(ENV, encoding="utf-8").read(); add = []
        for k, v in (("MAX_CHARS", "180"), ("MAX_BUBBLES", "3")):
            if not re.search(rf"^[ \t]*{k}[ \t]*=", e, re.M): add.append(f"{k}={v}")
        if add:
            open(ENV, "w", encoding="utf-8").write(e.rstrip("\n") + "\n" + "\n".join(add) + "\n"); print("[.env] ditambah:", ", ".join(add))
    print("Selesai. Restart bot-nya.")

main()
