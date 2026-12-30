#!/usr/bin/env python3
"""OpsDeck: toolkit operasional ringan untuk Termux / Linux (hanya library bawaan Python).

Perintah:
  status             kesehatan perangkat: perangkat, uptime, CPU load, memori, disk, baterai, IP
  net                latensi DNS / TCP / TLS ke Telegram, Gemini, Groq
  bot                kesehatan bot Luna: proses, tmux, log, .env, database, fitur terpasang
  backup             cadangan memori.db (SQLite backup API) + verifikasi + rotasi
  stb HOST           cek STB lewat SSH (uptime, disk, RAM, suhu, service, selisih jam)
  report             laporan kesehatan lengkap dalam Markdown
  watch              dasbor yang menyegarkan diri (Ctrl+C untuk keluar)
  menu (bawaan)      menu interaktif: kontrol bot, fitur, pengaturan, update, cadangan (saat dijalankan tanpa argumen)
  all                status + net + bot
  install            pasang perintah 'opsdeck' agar bisa dipanggil dari mana saja
  update             cek / tarik pembaruan dari GitHub (git pull --ff-only)
  scan               pindai rahasia & berkas pribadi sebelum upload ke GitHub (--hook: pasang pre-commit)
  setup              pemasang bertahap: lokasi, paket, clone, .env berpemandu, uji model Gemini, nyalakan bot
  rapikan            rapikan folder ke tata letak AI-GF/ (backup/, tools/); tidak menghapus apa pun
  snapshot VERSI     simpan bot.py saat ini ke AI-GF/backup/vVERSI + catatan perubahan
  self-update        perbarui opsdeck.py (tools)
  restore            kembalikan berkas yang terhapus
  publish            commit, push, tag, dan rilis GitHub
  start|stop|restart nyalakan / hentikan / restart bot;  boot = auto-start Termux:Boot
  1..17              nomor menu sebagai jalan pintas: 'opsdeck 11' sama dengan 'opsdeck scan'

Opsi umum: --dir FOLDER_BOT   --json   --color / --no-color
Kode keluar: 0 semua baik, 1 ada peringatan, 2 ada yang gagal (cocok untuk cron/skrip).
Tidak ada rahasia yang dicetak: nilai kunci/token tidak ditampilkan, dan log disamarkan.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import fnmatch
import getpass
import json
import os
import platform
import re
import shlex
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, asdict
from pathlib import Path

VERSION = "1.8"
BOT_SUBDIR = "AI-GF"
REPO_URL = os.environ.get("OPSDECK_REPO", "https://github.com/ShimaYuu205/Pacar-AI.git")
RAW_URL = os.environ.get("OPSDECK_RAW", "https://raw.githubusercontent.com/ShimaYuu205/Pacar-AI/main/opsdeck.py")
GEMINI_BASE = os.environ.get("OPSDECK_GEMINI_BASE", "https://generativelanguage.googleapis.com").rstrip("/")
TOKEN_RE = r"\d{6,}:[A-Za-z0-9_-]{30,}"
LINK_BOTFATHER = "https://t.me/BotFather"
LINK_USERINFO = "https://t.me/userinfobot"
LINK_GEMINI = "https://aistudio.google.com/api-keys"
LINK_GROQ = "https://console.groq.com/keys"
COLOR = False
LEVEL_RANK = {"ok": 0, "info": 0, "warn": 1, "fail": 2}
SECRET_RE = re.compile(r"\d{8,}:[A-Za-z0-9_-]{30,}|gsk_[A-Za-z0-9]{20,}|AQ\.[A-Za-z0-9_-]{20,}|AIza[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9_-]{20,}")


# ----------------------------------------------------------------- tampilan
def paint(code: str, text) -> str:
    return f"\033[{code}m{text}\033[0m" if COLOR else str(text)


BADGE = {"ok": ("32", " OK "), "info": ("36", "INFO"), "warn": ("33", "WARN"), "fail": ("31", "FAIL")}


def badge(level: str) -> str:
    code, label = BADGE[level]
    return "[" + paint("1;" + code, label) + "]"


def bar(pct: float, width: int = 16) -> str:
    pct = max(0.0, min(100.0, pct))
    n = round(width * pct / 100)
    col = "32" if pct < 70 else "33" if pct < 90 else "31"
    return paint(col, "█" * n) + paint("2", "░" * (width - n)) + f" {pct:3.0f}%"


@dataclass
class Check:
    group: str
    name: str
    level: str
    detail: str
    pct: float | None = None


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def human_age(sec: float) -> str:
    sec = int(max(0, sec))
    if sec < 90:
        return f"{sec} detik"
    if sec < 5400:
        return f"{sec // 60} menit"
    if sec < 172800:
        return f"{sec // 3600} jam {sec % 3600 // 60} menit"
    return f"{sec // 86400} hari {sec % 86400 // 3600} jam"


def redact(s: str) -> str:
    return SECRET_RE.sub("<disamarkan>", s)


def run(cmd: list[str], timeout: float = 6) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def level_by_pct(pct: float, warn: float, fail: float) -> str:
    return "fail" if pct >= fail else "warn" if pct >= warn else "ok"


# ----------------------------------------------------------------- pemeriksaan: sistem
def read_meminfo() -> dict | None:
    d = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            d[k] = int(v.split()[0]) * 1024
        return d
    except (OSError, ValueError, IndexError):
        return None


def battery():
    out = run(["termux-battery-status"], 5)
    if out:
        try:
            j = json.loads(out)
            return int(j["percentage"]), str(j.get("status", "")).lower()
        except (ValueError, KeyError, TypeError):
            pass
    base = Path("/sys/class/power_supply/battery")
    try:
        return int((base / "capacity").read_text()), (base / "status").read_text().strip().lower()
    except (OSError, ValueError):
        return None


def local_ip() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def check_system() -> list[Check]:
    g, out = "Sistem", []
    model, rel = run(["getprop", "ro.product.model"]), run(["getprop", "ro.build.version.release"])
    dev = f"{model} (Android {rel})" if model and rel else platform.platform()
    out.append(Check(g, "Perangkat", "info", f"{dev} | {platform.machine()}"))
    out.append(Check(g, "Python", "info", f"{platform.python_version()} | kernel {platform.release()}"))
    try:
        up = float(Path("/proc/uptime").read_text().split()[0])
        out.append(Check(g, "Uptime", "info", human_age(up)))
    except (OSError, ValueError, IndexError):
        out.append(Check(g, "Uptime", "info", run(["uptime", "-p"]) or "tidak tersedia"))
    try:
        l1, l5, l15 = os.getloadavg()
        cores = os.cpu_count() or 1
        lvl = "warn" if l1 > cores * 1.5 else "ok"
        out.append(Check(g, "CPU load", lvl, f"{l1:.2f} {l5:.2f} {l15:.2f} (1/5/15 mnt, {cores} inti)", min(100.0, l1 / cores * 100)))
    except (OSError, AttributeError):
        out.append(Check(g, "CPU load", "info", "dibatasi Android (tidak bisa dibaca)"))
    mem = read_meminfo()
    if mem and "MemTotal" in mem:
        avail = mem.get("MemAvailable", mem.get("MemFree", 0))
        pct = (mem["MemTotal"] - avail) / mem["MemTotal"] * 100
        out.append(Check(g, "Memori", level_by_pct(pct, 85, 95), f"{human_bytes(mem['MemTotal'] - avail)} / {human_bytes(mem['MemTotal'])}", pct))
    else:
        out.append(Check(g, "Memori", "info", "tidak bisa dibaca"))
    du = shutil.disk_usage(str(Path.home()))
    pct = du.used / du.total * 100
    out.append(Check(g, "Disk (home)", level_by_pct(pct, 85, 95), f"{human_bytes(du.used)} / {human_bytes(du.total)}, sisa {human_bytes(du.free)}", pct))
    bat = battery()
    if bat:
        p, st = bat
        charging = "charg" in st or st == "full"
        lvl = "fail" if p < 15 and not charging else "warn" if p < 30 and not charging else "ok"
        out.append(Check(g, "Baterai", lvl, f"{p}% ({st or 'status tidak diketahui'})", float(p)))
    else:
        out.append(Check(g, "Baterai", "info", "tidak tersedia"))
    ip = local_ip()
    out.append(Check(g, "Jaringan", "ok" if ip else "fail", f"IP lokal {ip}" if ip else "tidak ada koneksi jaringan"))
    return out


# ----------------------------------------------------------------- pemeriksaan: jaringan
TARGETS = [("Telegram API", "api.telegram.org"), ("Gemini API", "generativelanguage.googleapis.com"),
           ("Groq API", "api.groq.com"), ("Google DNS (DoH)", "dns.google")]


def probe(host: str, port: int = 443, timeout: float = 6.0) -> tuple[float, float, float]:
    t0 = time.perf_counter()
    ip = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0][4][0]
    t1 = time.perf_counter()
    sock = socket.create_connection((ip, port), timeout=timeout)
    t2 = time.perf_counter()
    tls = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
    t3 = time.perf_counter()
    tls.close()
    return (t1 - t0) * 1000, (t2 - t1) * 1000, (t3 - t2) * 1000


def check_net() -> list[Check]:
    g = "Jaringan"

    def one(target):
        name, host = target
        try:
            d, c, t = probe(host)
            total = d + c + t
            lvl = "ok" if total < 1200 else "warn"
            return Check(g, name, lvl, f"{total:.0f} ms total (DNS {d:.0f} | TCP {c:.0f} | TLS {t:.0f})")
        except (OSError, ssl.SSLError) as e:
            return Check(g, name, "fail", f"{type(e).__name__}: {str(e)[:60]}")

    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        return list(ex.map(one, TARGETS))


# ----------------------------------------------------------------- pemeriksaan: bot Luna
FEATURES = [("nyariin_tick", "Nyariin / kangen"), ("sapaan_tick", "Sapaan pagi-siang-malam"), ("check_reminders", "Pengingat"),
            ("on_voice", "Voice note"), ("balas_tertinggal", "Balas pesan terlewat"), ("shorten", "Balasan singkat"),
            ("proactive_tick", "Sapa duluan")]
SAFE_KEYS = ["PROVIDER", "MODEL", "NAMA_AI", "PANGGILAN", "IMAGE_PROVIDER", "STT_PROVIDER", "TTS_PROVIDER", "VOICE_REPLY",
             "PROACTIVE", "NYARIIN", "SAPA_AKTIF", "DEBOUNCE", "TEMPERATURE"]


CFG_PATH = Path.home() / ".opsdeck.json"


def cfg_load() -> dict:
    try:
        return json.loads(CFG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def cfg_save(d: dict) -> None:
    CFG_PATH.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        CFG_PATH.chmod(0o600)
    except OSError:
        pass


def _bot_dir_in(p: Path) -> Path | None:
    for c in (p, p / BOT_SUBDIR):
        if (c / "bot.py").exists():
            return c.resolve()
    return None


def find_bot_dir(arg: str | None = None) -> Path | None:
    cands = [arg] if arg else [os.environ.get("LUNA_DIR"), cfg_load().get("dir"), "~/Pacar-AI", "~/luna", "~/ai", "~/storage/downloads/ai", "."]
    for c in cands:
        if c:
            r = _bot_dir_in(Path(c).expanduser())
            if r:
                return r
    return None


def parse_env(path: Path) -> dict:
    d = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k, _, v = s.partition("=")
            d[k.strip()] = v.strip().strip("'\"")
    return d


def bot_processes() -> list[int]:
    pids = []
    for entry in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if entry.isdigit() and int(entry) != os.getpid():
            try:
                args = Path(f"/proc/{entry}/cmdline").read_bytes().decode(errors="replace").split("\0")
            except OSError:
                continue
            # cocok hanya untuk: python ... bot.py (bukan shell yang kebetulan menyebut bot.py)
            if args and Path(args[0]).name.startswith("python") and any(Path(a).name == "bot.py" for a in args[1:4]):
                pids.append(int(entry))
    return pids


def check_bot(dirpath: Path | None) -> list[Check]:
    g, out = "Bot Luna", []
    if not dirpath:
        return [Check(g, "Folder", "warn", "bot.py tidak ditemukan. Pakai --dir FOLDER atau set LUNA_DIR")]
    out.append(Check(g, "Folder", "info", str(dirpath)))
    # proses & tmux
    pids = bot_processes()
    out.append(Check(g, "Proses bot", "ok" if len(pids) == 1 else "fail" if not pids else "warn",
                     f"berjalan (PID {pids[0]})" if len(pids) == 1 else "tidak ada proses bot.py" if not pids
                     else f"{len(pids)} proses bot.py sekaligus (risiko error conflict Telegram)"))
    if shutil.which("tmux"):
        r = subprocess.run(["tmux", "has-session", "-t", "luna"], capture_output=True)
        out.append(Check(g, "Sesi tmux", "ok" if r.returncode == 0 else "warn", "sesi 'luna' aktif" if r.returncode == 0 else "sesi 'luna' tidak ada"))
    else:
        out.append(Check(g, "Sesi tmux", "info", "tmux tidak terpasang"))
    # fitur terpasang
    try:
        src = (dirpath / "bot.py").read_text(encoding="utf-8", errors="replace")
        have = [label for fn, label in FEATURES if re.search(rf"def {fn}\b", src)]
        miss = [label for fn, label in FEATURES if not re.search(rf"def {fn}\b", src)]
        out.append(Check(g, "Fitur terpasang", "ok" if not miss else "info", f"{len(have)}/{len(FEATURES)}: " + ", ".join(have)))
        if miss:
            out.append(Check(g, "Fitur belum ada", "info", ", ".join(miss)))
    except OSError as e:
        out.append(Check(g, "Fitur terpasang", "warn", f"bot.py tidak terbaca: {e}"))
    # .env
    envp = dirpath / ".env"
    if envp.exists():
        env = parse_env(envp)
        miss = [k for k in ("TELEGRAM_TOKEN", "OWNER_ID") if not env.get(k)]
        has_key = bool(env.get("API_KEY") or env.get("ANTHROPIC_API_KEY") or "localhost" in env.get("BASE_URL", ""))
        problems = []
        if miss:
            problems.append("kosong: " + ", ".join(miss))
        if not has_key:
            problems.append("API_KEY belum diisi")
        if env.get("TELEGRAM_TOKEN") and not re.fullmatch(r"\d{6,}:[A-Za-z0-9_-]{30,}", env["TELEGRAM_TOKEN"]):
            problems.append("format TELEGRAM_TOKEN tidak lazim (spasi/kutip?)")
        if env.get("OWNER_ID") and not env["OWNER_ID"].isdigit():
            problems.append("OWNER_ID harus angka")
        try:
            if float(env.get("TEMPERATURE", "0.9")) > 1.3:
                problems.append("TEMPERATURE tinggi (>1.3), jawaban bisa ngawur")
        except ValueError:
            problems.append("TEMPERATURE bukan angka")
        out.append(Check(g, "Konfigurasi .env", "warn" if problems else "ok", "; ".join(problems) or f"{len(env)} pengaturan, kunci terisi (nilai tidak ditampilkan)"))
        shown = ", ".join(f"{k}={env[k]}" for k in SAFE_KEYS if k in env)
        if shown:
            out.append(Check(g, "Pengaturan", "info", shown))
        try:
            mode = envp.stat().st_mode & 0o077
            if mode and not str(dirpath).startswith(("/storage", "/sdcard")) and "/storage/" not in str(dirpath):
                out.append(Check(g, "Izin .env", "warn", "terbaca grup/lainnya; jalankan: chmod 600 .env"))
        except OSError:
            pass
    else:
        out.append(Check(g, "Konfigurasi .env", "fail", ".env tidak ditemukan"))
    # log
    logp = dirpath / "luna.log"
    if logp.exists():
        size = logp.stat().st_size
        age = time.time() - logp.stat().st_mtime
        out.append(Check(g, "Aktivitas log", "ok" if age < 180 else "warn" if age < 900 else "fail",
                         f"entri terakhir {human_age(age)} lalu" + ("" if age < 180 else " (bot mungkin berhenti/macet)")))
        with logp.open("rb") as f:
            f.seek(max(0, size - 200_000))
            lines = f.read().decode("utf-8", errors="replace").splitlines()[-400:]
        errs = [ln for ln in lines if "ERROR" in ln or "Traceback" in ln]
        warns = [ln for ln in lines if "WARNING" in ln]
        conflict = any("Conflict" in ln for ln in lines[-100:])
        out.append(Check(g, "Galat di log", "fail" if conflict else "warn" if errs else "ok",
                         ("CONFLICT: token dipakai dua program sekaligus. " if conflict else "") +
                         f"{len(errs)} ERROR, {len(warns)} WARNING di ±400 baris terakhir" + (f" | terakhir: {redact(errs[-1].strip())[:90]}" if errs else "")))
        out.append(Check(g, "Ukuran log", "warn" if size > 5_000_000 else "info", human_bytes(size) + (" (besar, kecilkan: tail -n 1000 luna.log > x && mv x luna.log)" if size > 5_000_000 else "")))
    else:
        out.append(Check(g, "Aktivitas log", "info", "luna.log belum ada"))
    out += check_db(dirpath / "memori.db")
    return out


def check_db(path: Path) -> list[Check]:
    g = "Memori (DB)"
    if not path.exists():
        return [Check(g, "memori.db", "warn", "tidak ditemukan")]
    out = [Check(g, "Berkas", "info", f"{human_bytes(path.stat().st_size)}")]
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=3)
        q = lambda sql: con.execute(sql).fetchone()
        qc = q("PRAGMA quick_check")[0]
        out.append(Check(g, "Integritas", "ok" if qc == "ok" else "fail", qc))
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "messages" in tables:
            n = q("SELECT COUNT(*) FROM messages")[0]
            last = q("SELECT ts, role FROM messages ORDER BY id DESC LIMIT 1")
            detail = f"{n} pesan"
            if last:
                age = (dt.datetime.now().astimezone() - dt.datetime.fromisoformat(last[0])).total_seconds()
                detail += f" | terakhir dari {'Luna' if last[1] == 'assistant' else 'kamu'}, {human_age(age)} lalu"
                if last[1] == "user" and age > 600:
                    out.append(Check(g, "Pesan menggantung", "warn", f"pesan terakhir dari kamu belum dibalas ({human_age(age)})"))
            out.append(Check(g, "Riwayat chat", "info", detail))
        if "facts" in tables:
            out.append(Check(g, "Catatan fakta", "info", f"{q('SELECT COUNT(*) FROM facts')[0]} catatan"))
        if "reminders" in tables:
            out.append(Check(g, "Pengingat aktif", "info", f"{q('SELECT COUNT(*) FROM reminders WHERE sent=0')[0]} menunggu"))
        if "meta" in tables:
            meta = dict(con.execute("SELECT k, v FROM meta"))
            flags = [f"{k}={meta[k]}" for k in ("muted", "awaiting", "nyariin_n", "pro_count") if k in meta]
            if flags:
                out.append(Check(g, "Status internal", "info", ", ".join(flags)))
        con.close()
    except sqlite3.Error as e:
        out.append(Check(g, "Akses DB", "warn", f"{type(e).__name__}: {e}"))
    return out


# ----------------------------------------------------------------- cadangan
def do_backup(dirpath: Path | None, keep: int) -> list[Check]:
    g = "Cadangan"
    if not dirpath or not (dirpath / "memori.db").exists():
        return [Check(g, "memori.db", "fail", "tidak ditemukan (pakai --dir)")]
    dest_dir = dirpath / "cadangan"
    dest_dir.mkdir(exist_ok=True)
    dest = dest_dir / f"memori-{dt.datetime.now():%Y%m%d-%H%M%S}.db"
    src = sqlite3.connect(f"file:{dirpath / 'memori.db'}?mode=ro", uri=True, timeout=5)
    dst = sqlite3.connect(str(dest))
    with dst:
        src.backup(dst)
    ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
    src.close()
    dst.close()
    out = [Check(g, "Berkas cadangan", "ok" if ok == "ok" else "fail", f"{dest} ({human_bytes(dest.stat().st_size)}), verifikasi: {ok}")]
    old = sorted(dest_dir.glob("memori-*.db"))[:-keep] if keep > 0 else []
    for p in old:
        p.unlink()
    out.append(Check(g, "Rotasi", "info", f"simpan {keep} terbaru, hapus {len(old)} yang lama"))
    return out


# ----------------------------------------------------------------- STB lewat SSH
def check_stb(host: str, user: str, port: int, service: str) -> list[Check]:
    g = f"STB {host}"
    if not shutil.which("ssh"):
        return [Check(g, "SSH", "fail", "perintah ssh tidak ada (pkg install openssh)")]
    remote = ("uptime -p; echo ---; df -P / | tail -1; echo ---; free -m | sed -n 2p; echo ---; "
              f"systemctl is-active {service} 2>&1; echo ---; date +%s; echo ---; cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null")
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-p", str(port), f"{user}@{host}", remote]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        return [Check(g, "SSH", "fail", "waktu habis (STB mati / beda jaringan?)")]
    if r.returncode != 0:
        err = (r.stderr.strip().splitlines() or ["gagal tersambung"])[-1]
        hint = " | login kunci diperlukan: ssh-keygen lalu ssh-copy-id; sambung manual sekali untuk menyimpan host key" if "Permission denied" in err or "Host key" in err else ""
        return [Check(g, "SSH", "fail", redact(err)[:100] + hint)]
    parts = [p.strip() for p in r.stdout.split("---")]
    parts += [""] * (6 - len(parts))
    out = [Check(g, "SSH", "ok", f"tersambung sebagai {user}"), Check(g, "Uptime", "info", parts[0] or "?")]
    try:
        pct = float(parts[1].split()[4].rstrip("%"))
        out.append(Check(g, "Disk /", level_by_pct(pct, 85, 95), parts[1].split()[2] + " KB terpakai", pct))
    except (IndexError, ValueError):
        out.append(Check(g, "Disk /", "info", "tidak terbaca"))
    try:
        f = parts[2].split()
        pct = (int(f[1]) - int(f[6])) / int(f[1]) * 100
        out.append(Check(g, "Memori", level_by_pct(pct, 85, 95), f"{int(f[1]) - int(f[6])} / {f[1]} MB", pct))
    except (IndexError, ValueError):
        out.append(Check(g, "Memori", "info", "tidak terbaca"))
    out.append(Check(g, f"Service {service}", "ok" if parts[3] == "active" else "fail", parts[3] or "?"))
    try:
        skew = abs(int(parts[4]) - time.time())
        out.append(Check(g, "Jam sistem", "ok" if skew < 60 else "warn", f"selisih {skew:.0f} detik dari perangkat ini" + ("" if skew < 60 else " (cek NTP: timedatectl)")))
    except ValueError:
        pass
    try:
        temp = int(parts[5]) / 1000
        out.append(Check(g, "Suhu CPU", "ok" if temp < 70 else "warn" if temp < 80 else "fail", f"{temp:.0f} °C", min(100.0, temp)))
    except ValueError:
        pass
    return out


# ----------------------------------------------------------------- tampilan hasil
def summarize(checks: list[Check]) -> tuple[dict, int]:
    cnt = {"ok": 0, "info": 0, "warn": 0, "fail": 0}
    for c in checks:
        cnt[c.level] += 1
    code = max((LEVEL_RANK[c.level] for c in checks), default=0)
    return cnt, code


def header(title: str) -> None:
    now = dt.datetime.now().astimezone()
    print(paint("1;36", f"OpsDeck {VERSION}") + paint("2", f"  |  {platform.node()}  |  {now:%Y-%m-%d %H:%M:%S %Z}  |  {title}"))
    print(paint("2", "─" * 72))


def render(checks: list[Check]) -> int:
    group = None
    for c in checks:
        if c.group != group:
            group = c.group
            print("\n" + paint("1", f"▌ {group}"))
        extra = (bar(c.pct) + "  ") if c.pct is not None else ""
        print(f"  {badge(c.level)} {c.name:<18} {extra}{c.detail}")
    cnt, code = summarize(checks)
    verdict = {0: paint("1;32", "SEHAT"), 1: paint("1;33", "PERLU PERHATIAN"), 2: paint("1;31", "ADA YANG GAGAL")}[code]
    print("\n" + paint("2", "─" * 72))
    print(f"Ringkasan: {cnt['ok']} OK · {cnt['warn']} peringatan · {cnt['fail']} gagal · {cnt['info']} info   →   {verdict}")
    return code


def to_markdown(checks: list[Check]) -> str:
    now = dt.datetime.now().astimezone()
    cnt, code = summarize(checks)
    lines = [f"# Laporan Kesehatan OpsDeck", "", f"- Waktu: {now:%Y-%m-%d %H:%M:%S %Z}", f"- Host: {platform.node()}",
             f"- Ringkasan: {cnt['ok']} OK, {cnt['warn']} peringatan, {cnt['fail']} gagal", f"- Status: {['SEHAT', 'PERLU PERHATIAN', 'ADA YANG GAGAL'][code]}", "",
             "| Kelompok | Pemeriksaan | Status | Detail |", "|---|---|---|---|"]
    label = {"ok": "OK", "info": "INFO", "warn": "WARN", "fail": "FAIL"}
    for c in checks:
        lines.append(f"| {c.group} | {c.name} | {label[c.level]} | {c.detail.replace('|', '/')} |")
    return "\n".join(lines) + "\n"


def collect(args, parts: list[str]) -> list[Check]:
    checks: list[Check] = []
    if "status" in parts:
        checks += check_system()
    if "net" in parts:
        checks += check_net()
    if "bot" in parts:
        checks += check_bot(find_bot_dir(args.dir))
    return checks


def emit(args, checks: list[Check], title: str) -> int:
    if args.json:
        cnt, code = summarize(checks)
        print(json.dumps({"generated": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "host": platform.node(),
                          "summary": cnt, "exit_code": code, "checks": [asdict(c) for c in checks]}, ensure_ascii=False, indent=2))
        return code
    header(title)
    return render(checks)


# ----------------------------------------------------------------- konfigurasi .env (tanpa mencetak rahasia)
def env_set(path: Path, key: str, value: str) -> None:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    pat = re.compile(rf"^[ \t]*{re.escape(key)}[ \t]*=.*$", re.M)
    line = f"{key}={value}"
    text = pat.sub(lambda m: line, text, count=1) if pat.search(text) else text.rstrip("\n") + ("\n" if text else "") + line + "\n"
    path.write_text(text, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def bot_source(d: Path) -> str:
    try:
        return (d / "bot.py").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# ----------------------------------------------------------------- kontrol bot (tmux)
def have_tmux() -> bool:
    return bool(shutil.which("tmux"))


def tmux_alive() -> bool:
    return have_tmux() and subprocess.run(["tmux", "has-session", "-t", "luna"], capture_output=True).returncode == 0


SHORT_PERSONA_EXAMPLE = """Kamu adalah {nama}, teman ngobrol yang hangat, santai, dan peduli.
- Panggil pengguna dengan sebutan "{panggilan}".
- Balas singkat, natural seperti chat sehari-hari (1-3 kalimat).
- Hindari bahasa kaku atau terlalu formal.
- Ingat konteks obrolan sebelumnya dan sesekali tanya balik dengan tulus.
"""


RUN_SCRIPT = Path.home() / ".opsdeck-jalankan.sh"


def write_run_script(d: Path, py: str | None = None) -> Path:
    """Buat/perbarui jalankan.sh sesuai direktori bot asli (tidak hardcode)."""
    py_bin = py or cfg_load().get("python") or sys.executable
    sc = RUN_SCRIPT
    sh = "/data/data/com.termux/files/usr/bin/bash" if is_termux() and Path("/data/data/com.termux/files/usr/bin/bash").exists() else "/bin/bash"
    sc.write_text(
        f"#!{sh}\n"
        f"cd {shlex.quote(str(d.resolve()))} || exit 1\n"
        f"while true; do\n"
        f"  {shlex.quote(py_bin)} bot.py >> luna.log 2>&1\n"
        f"  sleep 10\n"
        f"done\n",
        encoding="utf-8",
    )
    try:
        sc.chmod(0o755)
    except OSError:
        pass
    return sc


def pid_file(d: Path) -> Path:
    return d / ".luna.pid"


def use_tmux_enabled() -> bool:
    return bool(cfg_load().get("use_tmux", have_tmux()))


def bot_start(d: Path, foreground: bool = False) -> str:
    d = d.resolve()
    py = cfg_load().get("python") or sys.executable
    if not (d / "bot.py").exists():
        return f"bot.py tidak ditemukan di {d}"
    script = write_run_script(d, py)

    if foreground:
        if bot_processes():
            return "ada proses bot.py yang sudah berjalan; hentikan dulu agar tidak bentrok token"
        print(paint("32", f"Menjalankan bot di {d} (Ctrl+C untuk berhenti)..."))
        subprocess.run([py, "bot.py"], cwd=str(d))
        return "bot dihentikan"

    if use_tmux_enabled() and have_tmux():
        if tmux_alive():
            return "bot sudah berjalan di sesi tmux 'luna'"
        if bot_processes():
            return "ada proses bot.py di luar tmux; hentikan dulu agar tidak bentrok token"
        if shutil.which("termux-wake-lock"):
            subprocess.run(["termux-wake-lock"], capture_output=True)
        r = subprocess.run(["tmux", "new", "-d", "-s", "luna", f"bash {shlex.quote(str(script))}"], capture_output=True, text=True)
        return "bot dimulai di sesi tmux 'luna'" if r.returncode == 0 else "gagal memulai: " + (r.stderr.strip() or "tidak diketahui")

    if bot_processes():
        return "bot sudah berjalan (tanpa tmux)"
    if shutil.which("termux-wake-lock"):
        subprocess.run(["termux-wake-lock"], capture_output=True)
    logf = open(d / "luna.log", "ab")
    proc = subprocess.Popen([py, "bot.py"], cwd=str(d), stdout=logf, stderr=logf, start_new_session=True)
    pid_file(d).write_text(str(proc.pid), encoding="utf-8")
    return f"bot dimulai tanpa tmux (PID {proc.pid}) di {d}"


def bot_stop(d: Path | None = None) -> str:
    stopped = []
    if have_tmux() and tmux_alive():
        subprocess.run(["tmux", "kill-session", "-t", "luna"], capture_output=True)
        stopped.append("sesi tmux 'luna'")
    if d and pid_file(d).exists():
        try:
            pid = int(pid_file(d).read_text(encoding="utf-8").strip())
            os.kill(pid, 15)
            stopped.append(f"PID {pid}")
        except (OSError, ValueError):
            pass
        try:
            pid_file(d).unlink()
        except OSError:
            pass
    for pid in bot_processes():
        try:
            os.kill(pid, 15)
            stopped.append(f"PID {pid}")
        except OSError:
            pass
    return ("bot dihentikan (" + ", ".join(dict.fromkeys(stopped)) + ")") if stopped else "bot tidak sedang berjalan"


def probe_model_detail(key: str, model: str) -> tuple[str, str, str, float]:
    """Mengembalikan (model, status, catatan, detik). status: ok | limit | busy | fail"""
    t0 = time.perf_counter()
    code, body = http_call(
        "POST",
        f"{GEMINI_BASE}/v1beta/models/{model}:generateContent",
        key,
        {"contents": [{"parts": [{"text": "Balas hanya dengan satu kata: OK"}]}], "generationConfig": {"maxOutputTokens": 100, "temperature": 0}},
        timeout=20,
    )
    sec = time.perf_counter() - t0
    if code == 200 and body.get("candidates"):
        return model, "ok", "aktif & merespons", sec
    msg = (body.get("error", {}) or {}).get("message", "")
    msg_short = msg.replace("\n", " ").strip()[:80]
    if code == 429:
        return model, "limit", "limit/cooldown (429)" + (f" | {msg_short}" if msg_short else ""), sec
    if code == 503:
        return model, "busy", "server sibuk (503)", sec
    note = {404: "tidak tersedia (404)", 400: "ditolak (400)", 401: "kunci ditolak (401)", 403: "tidak diizinkan (403)", 0: "jaringan gagal"}.get(code, f"kode {code}")
    return model, "fail", note + (f" | {msg_short}" if msg_short else ""), sec


def check_providers_menu(d: Path) -> None:
    envp = d / ".env"
    env = parse_env(envp) if envp.exists() else {}
    clear()
    title_bar("Cek provider & model Gemini")
    key = env.get("API_KEY", "")
    if placeholder(key) or len(key) < 20:
        print(paint("31", "API_KEY belum diisi atau tidak valid di .env."))
        pause()
        return
    print(f"Model utama saat ini   : {env.get('MODEL', '-')}")
    print(f"Model cadangan saat ini: {env.get('FALLBACK_MODELS', '-')}\n")
    print("Mengambil semua model Gemini yang mendukung generateContent...")
    code, body = http_call("GET", f"{GEMINI_BASE}/v1beta/models?pageSize=200", key)
    if code != 200:
        print(paint("31", f"Gagal mengambil daftar model (kode {code})."))
        pause()
        return
    skip = ("tts", "image", "embedding", "live", "audio", "transcribe", "translate", "robotics", "omni", "computer", "aqa", "imagen", "veo")
    names = [
        m["name"].split("/", 1)[1]
        for m in body.get("models", [])
        if "generateContent" in m.get("supportedGenerationMethods", [])
    ]
    cands = sorted(n for n in names if n.startswith("gemini") and not any(k in n for k in skip))
    print(f"Menguji {len(cands)} model (tiap uji memakai 1 request)...\n")
    with cf.ThreadPoolExecutor(max_workers=5) as ex:
        res = list(ex.map(lambda m: probe_model_detail(key, m), cands))
    order = {"ok": 0, "limit": 1, "busy": 2, "fail": 3}
    res.sort(key=lambda r: (order.get(r[1], 9), r[0]))
    cnt = {"ok": 0, "limit": 0, "busy": 0, "fail": 0}
    for i, (m, st, note, sec) in enumerate(res, 1):
        cnt[st] = cnt.get(st, 0) + 1
        mark = {"ok": paint("32", "✔"), "limit": paint("33", "⏳"), "busy": paint("33", "⚠"), "fail": paint("31", "✘")}[st]
        extra = f"  {sec:.1f} dtk" if st == "ok" else ""
        print(f"  {i:>2}  {m:<34} {mark} {note}{extra}")
    print(paint("2", f"\nRingkasan: {cnt['ok']} aktif · {cnt['limit']} limit/cooldown · {cnt['busy']} sibuk · {cnt['fail']} gagal"))
    good = [i for i, r in enumerate(res, 1) if r[1] in ("ok", "busy")]
    if good and confirm("\nPerbarui MODEL & FALLBACK_MODELS di .env dari hasil di atas?", False):
        raw = ask("Pilih nomor (pisah spasi/koma, pertama = utama; Enter = semua yang ✔ / ⚠ sibuk)> ")
        picks = [int(x) for x in re.split(r"[,\s]+", raw) if x.isdigit()] if raw else good
        picks = [p for p in dict.fromkeys(picks) if 1 <= p <= len(res)]
        if picks:
            chosen = [res[p - 1][0] for p in picks]
            env_set(envp, "MODEL", chosen[0])
            env_set(envp, "FALLBACK_MODELS", ",".join(chosen[1:]))
            print(paint("32", f"Tersimpan: utama={chosen[0]}, cadangan={','.join(chosen[1:]) or '-'}"))
            offer_restart(d)
    pause()


def menu_persona(d: Path) -> None:
    pfile = d / "persona.txt"
    exfile = d / "persona.example.txt"
    env = parse_env(d / ".env") if (d / ".env").exists() else {}
    nama = env.get("NAMA_AI", "Luna")
    panggilan = env.get("PANGGILAN", "kamu")
    while True:
        clear()
        title_bar("Persona bot")
        print(f"Berkas: {pfile} ({'ada' if pfile.exists() else 'belum ada'})\n")
        print("  1  Lihat persona saat ini")
        print("  2  Ubah / tulis persona baru")
        print("  3  Pakai contoh singkat (disarankan untuk mulai cepat)")
        print("  4  Reset ke persona bawaan (Luna / persona.example.txt)")
        print("  0  Kembali\n")
        c = ask("Pilih> ")
        if c in ("", "0"):
            return
        if c == "1":
            clear()
            title_bar("Isi persona.txt")
            print(pfile.read_text(encoding="utf-8", errors="replace") if pfile.exists() else paint("33", "persona.txt belum ada."))
            pause()
        elif c == "2":
            clear()
            title_bar("Tulis persona baru")
            print("Ketik persona baris demi baris. Akhiri dengan satu baris bertuliskan: SELESAI\n(Kosongkan & ketik SELESAI untuk batal)\n")
            lines = []
            while True:
                ln = ask("")
                if ln == "SELESAI":
                    break
                lines.append(ln)
            text = "\n".join(lines).strip()
            if text:
                if pfile.exists():
                    bak = d / f"persona.txt.lama-{dt.datetime.now():%Y%m%d-%H%M%S}"
                    shutil.copy2(pfile, bak)
                    print(f"Cadangan lama: {bak.name}")
                pfile.write_text(text + "\n", encoding="utf-8")
                print(paint("32", "persona.txt diperbarui."))
                offer_restart(d)
            pause()
        elif c == "3":
            sample = SHORT_PERSONA_EXAMPLE.format(nama=nama, panggilan=panggilan)
            print("\n" + paint("2", sample))
            if confirm("Pakai contoh singkat ini untuk persona.txt?", True):
                pfile.write_text(sample, encoding="utf-8")
                print(paint("32", "persona.txt diperbarui."))
                offer_restart(d)
            pause()
        elif c == "4":
            if exfile.exists() and confirm("Reset persona.txt ke persona.example.txt (Luna)?", False):
                shutil.copy2(exfile, pfile)
                print(paint("32", "persona.txt direset ke contoh bawaan."))
                offer_restart(d)
            pause()


def menu_tmux(d: Path) -> None:
    while True:
        cfg = cfg_load()
        cur = bool(cfg.get("use_tmux", have_tmux()))
        clear()
        title_bar("Pengaturan tmux & jalur run")
        print(f"  tmux terpasang  : {'ya' if have_tmux() else 'tidak'}")
        print(f"  Mode saat ini   : {paint('32', 'tmux aktif') if cur else paint('33', 'tanpa tmux (nohup / background)')}")
        print(f"  Folder bot      : {d.resolve()}")
        print(f"  Skrip jalankan  : {RUN_SCRIPT}\n")
        print("  1  Aktifkan mode tmux")
        print("  2  Matikan mode tmux (jalan background tanpa tmux)")
        print("  3  Buat ulang skrip jalankan sesuai folder bot saat ini")
        print("  4  Jalankan bot langsung di foreground (tanpa tmux, Ctrl+C berhenti)")
        print("  0  Kembali\n")
        c = ask("Pilih> ")
        if c in ("", "0"):
            return
        if c == "1":
            if not have_tmux():
                print(paint("33", "tmux belum terpasang (pkg install tmux / apt install tmux)."))
            else:
                cfg["use_tmux"] = True
                cfg_save(cfg)
                print(paint("32", "Mode tmux diaktifkan."))
            pause()
        elif c == "2":
            cfg["use_tmux"] = False
            cfg_save(cfg)
            print(paint("32", "Mode tmux dimatikan. 'opsdeck start' akan memakai nohup background."))
            pause()
        elif c == "3":
            sc = write_run_script(d)
            print(paint("32", f"Skrip diperbarui ke: {d.resolve()} ({sc})"))
            pause()
        elif c == "4":
            bot_start(d, foreground=True)
            pause()


def follow_log(path: Path, first: int = 30) -> None:
    if not path.exists():
        print("luna.log belum ada.")
        return
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()[-first:]:
        print(redact(ln))
    print(paint("2", "--- mengikuti log, Ctrl+C untuk kembali ---"))
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            f.seek(0, 2)
            while True:
                line = f.readline()
                if line:
                    print(redact(line.rstrip()))
                else:
                    time.sleep(0.5)
    except KeyboardInterrupt:
        print()


# ----------------------------------------------------------------- update lewat git
def git(d: Path, *a: str, timeout: float = 60) -> tuple[int, str, str]:
    try:
        r = subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)


def repo_root(d: Path) -> Path | None:
    if not shutil.which("git"):
        return None
    rc, top, _ = git(d, "rev-parse", "--show-toplevel")
    return Path(top) if rc == 0 and top else None


def find_repo(arg: str | None = None) -> Path | None:
    """Cari folder repo walaupun bot.py / berkas lain sudah terhapus."""
    for c in (arg, cfg_load().get("dir"), str(Path(__file__).resolve().parent), "~/Pacar-AI", "~/storage/downloads/Pacar-AI", "."):
        if not c:
            continue
        p = Path(c).expanduser()
        while not p.exists() and p != p.parent:
            p = p.parent
        top = repo_root(p)
        if top and git(top, "cat-file", "-e", f"HEAD:{BOT_SUBDIR}/bot.py")[0] == 0:
            return top
    return None


def changed_files(top: Path, kind: str) -> list[str]:
    _, out, _ = git(top, "diff", "--name-only", f"--diff-filter={kind}", "HEAD")
    return out.splitlines()


def restore_deleted(top: Path, assume_yes: bool = False) -> list[Check]:
    g = "Pulihkan"
    gone = changed_files(top, "D")
    if not gone:
        return [Check(g, "Berkas", "ok", "tidak ada berkas repo yang hilang")]
    print("\nBerkas yang hilang:\n" + "\n".join(f"  {i}  {f}" for i, f in enumerate(gone, 1)))
    if not assume_yes:
        raw = ask("Nomor yang dikembalikan (Enter = semua, 0 = batal)> ")
        if raw == "0":
            return [Check(g, "Dibatalkan", "info", "tidak ada yang diubah")]
        if raw:
            gone = [gone[int(x) - 1] for x in re.split(r"[,\s]+", raw) if x.isdigit() and 1 <= int(x) <= len(gone)]
    if not gone:
        return [Check(g, "Berkas", "info", "tidak ada nomor yang cocok")]
    rc, _, err = git(top, "checkout", "HEAD", "--", *gone)
    if rc != 0:
        return [Check(g, "Berkas", "fail", redact(err)[:110])]
    return [Check(g, "Berkas", "ok", f"{len(gone)} berkas dikembalikan"),
            Check(g, "Catatan", "info", ".env, persona.txt, dan memori.db tidak ada di GitHub; memori.db bisa diambil dari folder cadangan/")]


def download_opsdeck(dest: Path) -> list[Check]:
    g = "Update"
    try:
        req = urllib.request.Request(f"{RAW_URL}?t={int(time.time())}", headers={"user-agent": "opsdeck", "cache-control": "no-cache"})
        with urllib.request.urlopen(req, timeout=30) as r:
            new = r.read().decode("utf-8")
        compile(new, "opsdeck.py", "exec")
        remote = re.search(r'^VERSION = "([^"]+)"', new, re.M).group(1)
    except Exception as e:
        return [Check(g, "Unduh", "fail", f"{type(e).__name__}: {str(e)[:80]} (repo private atau internet bermasalah)")]
    if dest.exists():
        if new == dest.read_text(encoding="utf-8"):
            return [Check(g, "Status", "ok", f"sudah terbaru (v{remote})")]
        if version_key(remote) < version_key(VERSION):
            return [Check(g, "Status", "info", f"versi di GitHub (v{remote}) lebih lama; tidak ditimpa")]
        shutil.copy2(dest, dest.with_name(dest.name + ".bak"))
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.write_text(new, encoding="utf-8")
    tmp.replace(dest)
    return [Check(g, "Status", "ok", f"opsdeck v{remote} diunduh ke {dest}; jalankan ulang")]


LATEST_CACHE = Path.home() / ".opsdeck-latest.json"


def latest_version(force: bool = False) -> str | None:
    """Versi opsdeck di GitHub. Dicek paling sering tiap 6 jam agar menu tetap cepat (dan aman saat offline)."""
    try:
        c = json.loads(LATEST_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        c = {}
    if not force and time.time() - c.get("at", 0) < 6 * 3600:
        return c.get("version")
    ver = c.get("version")
    try:
        req = urllib.request.Request(f"{RAW_URL}?t={int(time.time())}", headers={"user-agent": "opsdeck"})
        with urllib.request.urlopen(req, timeout=4) as r:
            m = re.search(r'^VERSION = "([^"]+)"', r.read().decode("utf-8"), re.M)
        ver = m.group(1) if m else ver
    except (OSError, ValueError):
        pass
    try:
        LATEST_CACHE.write_text(json.dumps({"at": time.time(), "version": ver}), encoding="utf-8")
    except OSError:
        pass
    return ver


def version_line(force: bool = False) -> str:
    base = f"OpsDeck: v{VERSION}"
    try:
        disk = re.search(r'^VERSION = "([^"]+)"', Path(__file__).read_text(encoding="utf-8"), re.M).group(1)
    except (OSError, AttributeError):
        disk = VERSION
    if version_key(disk) > version_key(VERSION):
        return base + paint("33", f" | v{disk} sudah diunduh, keluar lalu buka lagi")
    new = latest_version(force)
    if not new:
        return base + paint("2", " | versi terbaru belum bisa dicek (offline?)")
    if version_key(new) > version_key(VERSION):
        return base + paint("33", f" | terbaru: v{new} → pilih 9 untuk update")
    if version_key(new) < version_key(VERSION):
        return base + paint("2", f" | di GitHub masih v{new} (rilis lewat menu 21)")
    return base + paint("32", " | sudah terbaru")


def check_update(d: Path, pull: bool = False) -> tuple[list[Check], list[str]]:
    """Satu pintu update: bot + opsdeck sekaligus dari cabang main."""
    g = "Update"
    if not shutil.which("git"):
        return [Check(g, "git", "fail", "git belum terpasang (pkg install git / apt install git)")], []
    top = repo_root(d)
    if not top:
        return (download_opsdeck(Path(__file__).resolve()) if pull else [Check(g, "Status", "warn", "bukan repo git; hanya opsdeck.py yang bisa diunduh")]), []
    rc, _, err = git(top, "fetch", "--quiet", "--tags", "--force", "origin", timeout=120)
    if rc != 0:
        return [Check(g, "Fetch", "fail", redact(err)[:110] or "gagal menghubungi GitHub")], []
    _, branch, _ = git(top, "rev-parse", "--abbrev-ref", "HEAD")
    _, cnt, _ = git(top, "rev-list", "--left-right", "--count", "HEAD...origin/main")
    try:
        ahead, behind = (int(x) for x in cnt.split())
    except ValueError:
        return [Check(g, "Status", "fail", "cabang origin/main tidak ditemukan")], []
    out = [Check(g, "Versi lokal", "info", f"v{VERSION} | {branch}")]
    gone = changed_files(top, "D")
    if gone:
        out.append(Check(g, "Berkas hilang", "warn", f"{len(gone)} berkas; kembalikan lewat menu 15"))
    if behind == 0:
        return out + [Check(g, "Status", "ok", "sudah versi terbaru" + (f" ({ahead} commit belum di-push)" if ahead else ""))], []
    out.append(Check(g, "Status", "warn", f"tertinggal {behind} commit"))
    if not pull:
        return out, []
    if ahead:
        return out + [Check(g, "Tarik", "fail", "ada commit lokal yang belum di-push dan GitHub juga berubah; tidak ditimpa. Jalankan: git pull --rebase")], []
    _, files, _ = git(top, "diff", "--name-only", "HEAD", "origin/main")
    incoming = files.splitlines()
    modified = changed_files(top, "M")
    if "AI-GF/jalankan.sh" in modified:   # ditulis ulang oleh OpsDeck versi lama; aman dikembalikan
        git(top, "checkout", "HEAD", "--", "AI-GF/jalankan.sh")
        modified.remove("AI-GF/jalankan.sh")
    clash = [f for f in modified if f in incoming or branch != "main"]
    if clash:
        print("\nBerkas ini kamu ubah di perangkat ini:\n  " + "\n  ".join(clash))
        if not sys.stdin.isatty() or not confirm("Simpan salinannya ke cadangan/ lalu pakai versi GitHub?", False):
            return out + [Check(g, "Tarik", "fail", "dibatalkan agar perubahanmu tidak hilang")], []
        keep = top / "cadangan" / f"update-{dt.datetime.now():%Y%m%d-%H%M%S}"
        for f in clash:
            (keep / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(top / f, keep / f)
        git(top, "checkout", "HEAD", "--", *clash)
        out.append(Check(g, "Cadangan", "ok", str(keep)))
    if branch != "main":
        rc, _, err = git(top, "checkout", "main")
        if rc != 0:
            return out + [Check(g, "Pindah ke main", "fail", redact(err)[:110])], []
    rc, _, err = git(top, "merge", "--ff-only", "origin/main", timeout=120)
    if rc != 0:
        return out + [Check(g, "Tarik", "fail", redact(err)[:160])], []
    return out + [Check(g, "Tarik", "ok", f"{len(incoming)} berkas diperbarui; jalankan ulang opsdeck")], incoming


# ----------------------------------------------------------------- rilis: commit, push, tag, GitHub release
def next_version(top: Path) -> str:
    _, tags, _ = git(top, "tag", "--sort=-v:refname")
    nums = list(version_key(tags.splitlines()[0])) if tags else [1, -1]
    nums[-1] += 1
    cur = file_version(top)
    return cur if version_key(cur) > version_key(".".join(map(str, nums))) else ".".join(map(str, nums))


def file_version(top: Path) -> str:
    try:
        return re.search(r'^VERSION = "([^"]*)"', (top / "opsdeck.py").read_text(encoding="utf-8"), re.M).group(1)
    except (OSError, AttributeError):
        return "0"


def github_slug(top: Path) -> str | None:
    _, url, _ = git(top, "remote", "get-url", "origin")
    m = re.search(r"github\.com[:/]+([^/]+)/(.+?)(?:\.git)?/?$", url)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def github_token() -> str | None:
    tok = os.environ.get("GITHUB_TOKEN") or cfg_load().get("gh_token")
    if tok:
        return tok
    print("\nPerlu token GitHub untuk push dan membuat Release.\n"
          "  Buat di: https://github.com/settings/personal-access-tokens/new\n"
          "  Pilih repo bot saja, izin 'Contents: Read and write'.")
    tok = ask_secret("Token GitHub", lambda s: s.startswith(("github_pat_", "ghp_")), "harus diawali github_pat_ atau ghp_")
    if tok and confirm("Simpan token di ~/.opsdeck.json (hanya perangkat ini)?", True):
        cfg = cfg_load()
        cfg["gh_token"] = tok
        cfg_save(cfg)
    return tok


def git_push(top: Path, token: str | None, *refs: str) -> bool:
    env, helper = dict(os.environ), None
    args = ["git", "-C", str(top)]
    if token:
        sh = os.environ["PREFIX"] + "/bin/sh" if is_termux() else "/bin/sh"
        helper = Path.home() / ".opsdeck-askpass.sh"
        helper.write_text(f'#!{sh}\ncase "$1" in Username*) echo x-access-token;; *) echo "$OPSDECK_GH_TOKEN";; esac\n', encoding="utf-8")
        helper.chmod(0o700)
        env.update(GIT_ASKPASS=str(helper), OPSDECK_GH_TOKEN=token, GIT_TERMINAL_PROMPT="0")
        args += ["-c", "credential.helper="]
    try:
        return subprocess.run(args + ["push", "--atomic", "origin", *refs], env=env).returncode == 0
    finally:
        if helper:
            helper.unlink(missing_ok=True)


def github_release(slug: str, token: str | None, tag: str, notes: str) -> Check:
    g = "Rilis"
    manual = f"buat manual: https://github.com/{slug}/releases/new?tag={tag}"
    if not token:
        return Check(g, "GitHub Release", "warn", manual)
    req = urllib.request.Request(f"https://api.github.com/repos/{slug}/releases",
                                 data=json.dumps({"tag_name": tag, "name": tag, "body": notes}).encode(),
                                 headers={"authorization": f"Bearer {token}", "accept": "application/vnd.github+json", "user-agent": "opsdeck"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return Check(g, "GitHub Release", "ok", json.loads(r.read())["html_url"])
    except urllib.error.HTTPError as e:
        why = {401: "token salah/kedaluwarsa", 403: "token tanpa izin Contents write", 404: "token tidak punya akses ke repo", 422: "release untuk tag ini sudah ada"}.get(e.code, f"kode {e.code}")
        return Check(g, "GitHub Release", "fail", f"{why}; {manual}")
    except (OSError, ValueError, KeyError) as e:
        return Check(g, "GitHub Release", "fail", f"{type(e).__name__}; {manual}")


def ask_notes(default: str) -> str:
    print("\nCatatan rilis, satu poin per baris. Baris kosong = selesai (langsung Enter = otomatis).")
    lines = []
    while True:
        ln = ask("- ")
        if not ln:
            break
        lines.append(f"- {ln}")
    return "\n".join(lines) or default


def publish(d: Path) -> list[Check]:
    g = "Rilis"

    def fail(what: str, why: str) -> list[Check]:
        return [Check(g, what, "fail", why)]

    top = repo_root(d)
    slug = github_slug(top) if top else None
    if not top or not slug:
        return fail("Repo", "folder ini bukan repo GitHub")
    if git(top, "rev-parse", "--abbrev-ref", "HEAD")[1] != "main":
        return fail("Cabang", "harus di cabang main (jalankan Update dulu)")
    rc, _, err = git(top, "fetch", "--quiet", "--tags", "origin", timeout=120)
    if rc != 0:
        return fail("Fetch", redact(err)[:110])
    if git(top, "rev-list", "--count", "HEAD..origin/main")[1] != "0":
        return fail("Sinkron", "GitHub lebih baru; jalankan Update (menu 9) dulu")
    if changed_files(top, "D"):
        print(paint("33", "Ada berkas terhapus: " + ", ".join(changed_files(top, "D"))))
        if not confirm("Ikut HAPUS dari GitHub? (N = batal, kembalikan lewat menu 15)", False):
            return fail("Berkas hilang", "dibatalkan")
    for key, label in (("user.name", "Nama untuk commit"), ("user.email", "Email untuk commit")):
        if not git(top, "config", key)[1]:
            v = ask(f"{label}> ")
            if not v:
                return fail("Identitas git", "wajib diisi")
            git(top, "config", key, v)

    if "AI-GF/jalankan.sh" in changed_files(top, "M"):   # berisi jalur perangkat ini (ditulis OpsDeck lama)
        git(top, "checkout", "HEAD", "--", "AI-GF/jalankan.sh")
    _, dirty, _ = git(top, "status", "--porcelain")
    ahead = git(top, "rev-list", "--count", "origin/main..HEAD")[1] != "0"
    head_tags = git(top, "tag", "--points-at", "HEAD")[1].split()
    if not dirty and not ahead and head_tags:   # sudah di-push & bertag: mungkin Release-nya saja belum ada
        tag = head_tags[-1]
        if not confirm(f"Tidak ada perubahan. Buat GitHub Release untuk tag {tag}?", False):
            return [Check(g, "Status", "ok", "tidak ada yang perlu dirilis")]
        return [github_release(slug, github_token(), tag, ask_notes(f"Rilis {tag}"))]

    default = next_version(top)
    ver = ask(f"\nVersi baru [{default}]> ").lstrip("vV") or default
    if not re.fullmatch(r"\d+(\.\d+){0,3}", ver):
        return fail("Versi", "format angka, mis. 1.6")
    if git(top, "rev-parse", "-q", "--verify", f"refs/tags/{ver}")[0] == 0:
        return fail("Versi", f"tag {ver} sudah ada")
    if version_key(ver) < version_key(file_version(top)):
        return fail("Versi", f"lebih rendah dari opsdeck.py (v{file_version(top)}); perangkat lain tidak akan menganggapnya baru")
    notes = ask_notes("\n".join("- Ubah " + x.split()[-1] for x in dirty.splitlines()[:15]) or f"- Rilis {ver}")

    exclude = top / ".git" / "info" / "exclude"
    text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if ".luna.pid" not in text:
        exclude.write_text(text + "\n.luna.pid\n", encoding="utf-8")
    ops = top / "opsdeck.py"
    if ops.exists():   # samakan VERSION dengan tag agar perangkat lain tahu ada yang baru
        src = ops.read_text(encoding="utf-8")
        ops.write_text(re.sub(r'^VERSION = "[^"]*"', f'VERSION = "{ver}"', src, count=1, flags=re.M), encoding="utf-8")
    if confirm("Simpan juga salinan versi ke AI-GF/backup/?", True):
        do_snapshot(top / BOT_SUBDIR, ver, notes.replace("\n", " "), True)

    git(top, "add", "-A")
    bad = [c for c in scan_files(top, staged=True) if c.level == "fail"]
    if bad:
        git(top, "reset", "-q")
        return [Check(g, "Dibatalkan", "fail", "ada rahasia/berkas pribadi")] + bad
    _, staged, _ = git(top, "diff", "--cached", "--name-status")
    print("\nYang akan dikirim:\n" + (staged or "(commit yang belum di-push)"))
    if not confirm(f"\nKirim sebagai versi {ver} ke {slug}?", False):
        git(top, "reset", "-q")
        return [Check(g, "Dibatalkan", "info", "belum ada yang di-commit")]
    if staged:
        rc, out, err = git(top, "commit", "-m", f"versi {ver}", "-m", notes)
        if rc != 0:
            return fail("Commit", redact(err or out)[:160])
    rc, _, err = git(top, "tag", "-a", ver, "-m", notes)
    if rc != 0:
        return fail("Tag", redact(err)[:110])
    token = github_token()
    if not git_push(top, token, "main", ver):
        git(top, "tag", "-d", ver)
        if token and confirm("Push gagal. Hapus token tersimpan?", False):
            cfg = cfg_load()
            cfg.pop("gh_token", None)
            cfg_save(cfg)
        return fail("Push", "gagal (cek token/internet). Commit tetap tersimpan; ulangi menu 21")
    return [Check(g, "Push", "ok", f"main dan tag {ver} terkirim"), github_release(slug, token, ver, notes)]


# ----------------------------------------------------------------- pindai rilis (sebelum upload ke GitHub)
RISKY_NAMES = [(".env", "fail", "berisi kunci/token"), ("*.db", "fail", "database pribadi (riwayat chat)"), ("*.sqlite*", "fail", "database pribadi"),
               ("*.log", "fail", "log bisa memuat data pribadi"), ("*.pem", "fail", "kunci privat"), ("*.key", "fail", "kunci privat"),
               ("id_rsa*", "fail", "kunci SSH privat"), (".opsdeck.json", "warn", "konfigurasi lokal"), ("persona.txt", "warn", "persona pribadi, pastikan nyaman dipublikasikan"),
               ("*.bak*", "warn", "salinan cadangan (kemungkinan memuat isi lama)"), ("opsdeck-report-*.md", "warn", "laporan kesehatan lokal")]
SKIP_DIRS = {".git", "__pycache__", "venv", ".venv", "node_modules"}


def real_secret(line: str) -> bool:
    """Pola token/kunci asli. Contoh palsu (xxxxxxxx, 00000000, dst.) dan baris bertanda 'opsdeck:ignore' diabaikan."""
    if "opsdeck:ignore" in line:
        return False
    return any(not re.search(r"(.)\1{7,}", m.group(0)) for m in SECRET_RE.finditer(line))


def scan_files(root: Path, staged: bool = False) -> list[Check]:
    g = "Pindai rilis"
    files: list[str] = []
    mode = ""
    if shutil.which("git") and (root / ".git").exists():
        if staged:
            _, o, _ = git(root, "diff", "--cached", "--name-only", "--diff-filter=ACM")
            mode = "berkas yang akan di-commit (staged)"
        else:
            _, o, _ = git(root, "ls-files", "--cached", "--others", "--exclude-standard")
            mode = "berkas yang akan masuk repo (sesuai .gitignore)"
        files = [x for x in o.splitlines() if x]
    else:
        mode = "SEMUA berkas (folder ini bukan repo git, .gitignore belum berlaku)"
        for dp, dn, fn in os.walk(root):
            dn[:] = [x for x in dn if x not in SKIP_DIRS]
            files += [str((Path(dp) / f).relative_to(root)) for f in fn]
    out = [Check(g, "Cakupan", "info", f"{len(files)} {mode}")]
    bad = 0
    for rel in sorted(files):
        p = root / rel
        name = p.name
        for pat, lvl, why in RISKY_NAMES:
            if fnmatch.fnmatch(name, pat) or (pat == ".env" and name == ".env"):
                out.append(Check(g, "Berkas pribadi", lvl, f"{rel}: {why}"))
                bad += 1
                break
        try:
            size = p.stat().st_size
        except OSError:
            continue
        if size > 5_000_000:
            out.append(Check(g, "Berkas besar", "warn", f"{rel} ({human_bytes(size)})"))
            bad += 1
        if size < 2_000_000 and not name.endswith((".db", ".png", ".jpg", ".zip", ".ogg", ".mp3")):
            try:
                text = p.read_bytes().decode("utf-8", errors="ignore")
            except OSError:
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if real_secret(line):
                    out.append(Check(g, "Rahasia di isi", "fail", f"{rel} baris {i} memuat pola token/kunci (nilai disembunyikan)"))
                    bad += 1
                    break
    if bad == 0:
        out.append(Check(g, "Hasil", "ok", "tidak ada rahasia atau berkas pribadi terdeteksi"))
    return out


def install_hook(root: Path) -> Check:
    g = "Pindai rilis"
    hooks = root / ".git" / "hooks"
    if not hooks.is_dir():
        return Check(g, "Hook pre-commit", "warn", "folder .git tidak ada (jalankan git init dulu)")
    hook = hooks / "pre-commit"
    hook.write_text('#!/bin/sh\n# dipasang oleh OpsDeck: mencegah commit yang memuat rahasia / berkas pribadi\n'
                    'root="$(git rev-parse --show-toplevel)"\n'
                    f'"{sys.executable}" "{Path(__file__).resolve()}" scan --staged --dir "$root"\ncode=$?\n'
                    '[ "$code" -ge 2 ] && { echo "OpsDeck: commit dibatalkan (ada rahasia/berkas pribadi)"; exit 1; }\nexit 0\n', encoding="utf-8")
    hook.chmod(0o755)
    return Check(g, "Hook pre-commit", "ok", f"terpasang di {hook}")


# ----------------------------------------------------------------- pasang perintah 'opsdeck'
def install_launcher(arg: str | None = None, script: Path | None = None) -> list[Check]:
    g = "Instalasi"
    prefix = os.environ.get("PREFIX", "")
    termux = "com.termux" in prefix and (Path(prefix) / "bin").is_dir()
    bindir = Path(prefix) / "bin" if termux else Path.home() / ".local" / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    wrapper = bindir / "opsdeck"
    sh = str(Path(prefix) / "bin" / "sh") if termux else "/bin/sh"
    target = (script or Path(__file__)).resolve()
    q, qd = shlex.quote(str(target)), shlex.quote(str(target.parent))
    wrapper.write_text(f"""#!{sh}
S={q}
if [ ! -f "$S" ]; then
  echo "opsdeck.py hilang, memulihkan..."
  git -C {qd} checkout HEAD -- opsdeck.py 2>/dev/null || {{
    S="$HOME/.opsdeck-bootstrap.py"
    curl -fsSL -o "$S" {shlex.quote(RAW_URL)} || exit 1
  }}
fi
exec {shlex.quote(sys.executable)} "$S" "$@"
""", encoding="utf-8")
    wrapper.chmod(0o755)
    out = [Check(g, "Perintah", "ok", f"{wrapper}  →  ketik: opsdeck")]
    d = find_bot_dir(arg)
    if d:
        cfg = cfg_load()
        cfg["dir"] = str(d)
        cfg_save(cfg)
        out.append(Check(g, "Folder bot", "ok", f"{d} (disimpan di ~/.opsdeck.json)"))
    else:
        out.append(Check(g, "Folder bot", "warn", "bot.py belum ditemukan; pakai --dir atau set LUNA_DIR"))
    if not termux and str(bindir) not in os.environ.get("PATH", "").split(":"):
        out.append(Check(g, "PATH", "warn", f"tambahkan ke ~/.bashrc: export PATH=\"{bindir}:$PATH\""))
    return out


# ----------------------------------------------------------------- menu interaktif
class Keluar(Exception):
    pass


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        raise Keluar


def confirm(prompt: str, default: bool = False) -> bool:
    s = ask(prompt + (" [Y/n] " if default else " [y/N] ")).lower()
    return default if not s else s in ("y", "ya", "yes")


def pause() -> None:
    try:
        input(paint("2", "\nTekan Enter untuk kembali..."))
    except EOFError:
        raise Keluar


def clear() -> None:
    if sys.stdout.isatty():
        print("\033[2J\033[H", end="")


def title_bar(text: str) -> None:
    now = dt.datetime.now().astimezone()
    print(paint("1;36", f"OpsDeck {VERSION}") + paint("2", f"  |  {platform.node()}  |  {now:%d %b %Y %H:%M}  |  ") + paint("1", text))
    print(paint("2", "─" * 64))


TOGGLES = [("PROACTIVE", "Sapa duluan", ["1", "0"], "proactive_tick", "0"),
           ("NYARIIN", "Nyariin / kangen", ["1", "0"], "nyariin_tick", "1"),
           ("SAPA_AKTIF", "Sapaan pagi-siang-malam", ["1", "0"], "sapaan_tick", "1"),
           ("VOICE_REPLY", "Balasan suara (auto/always/never)", ["auto", "always", "never"], "on_voice", "auto"),
           ("IMAGE_PROVIDER", "Gambar / selfie", ["pollinations", "gemini", "none"], None, "pollinations"),
           ("STT_PROVIDER", "Mendengar voice note (STT)", ["gemini", "openai", "none"], "on_voice", "gemini"),
           ("TTS_PROVIDER", "Berbicara (TTS)", ["edge", "gemini", "openai", "none"], "on_voice", "edge")]
OFF_VALUES = {"0", "none", "never"}


def v_int(lo: int, hi: int):
    return lambda s: (s.isdigit() and lo <= int(s) <= hi, f"harus angka {lo}-{hi}")


def v_float(lo: float, hi: float):
    def f(s):
        try:
            return lo <= float(s) <= hi, f"harus angka {lo:g}-{hi:g}"
        except ValueError:
            return False, f"harus angka {lo:g}-{hi:g}"
    return f


def v_tz(s: str):
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(s)
        return True, ""
    except Exception:
        return False, "zona waktu tidak dikenal (contoh: Asia/Jakarta, Asia/Makassar)"


def v_sapa(s: str):
    ok = bool(re.fullmatch(r"[A-Za-z_]+=\d{1,2}:\d{2}-\d{1,2}:\d{2}(,[A-Za-z_]+=\d{1,2}:\d{2}-\d{1,2}:\d{2})*", s))
    return ok, "format: pagi=06:30-08:30,siang=11:45-13:15,malam=21:30-22:45"


def v_text(s: str):
    return bool(s) and len(s) <= 120 and "\n" not in s, "tidak boleh kosong"


SETTINGS = [("NAMA_AI", "Nama AI", v_text), ("PANGGILAN", "Panggilan untukmu", v_text), ("TZ_NAME", "Zona waktu", v_tz),
            ("ACTIVE_FROM", "Jam aktif sapa duluan: mulai (0-23)", v_int(0, 23)), ("ACTIVE_TO", "Jam aktif sapa duluan: selesai (1-24)", v_int(1, 24)),
            ("NYARIIN_FROM", "Jam aktif nyariin: mulai (0-23)", v_int(0, 23)), ("NYARIIN_TO", "Jam aktif nyariin: selesai (1-24)", v_int(1, 24)),
            ("SAPA_JADWAL", "Jadwal sapaan rutin", v_sapa), ("MODEL", "Model AI utama", v_text), ("FALLBACK_MODELS", "Model cadangan (pisah koma)", lambda s: (len(s) <= 300, "terlalu panjang")),
            ("TEMPERATURE", "Kreativitas jawaban (0-2, saran 0.9-1.2)", v_float(0, 2)), ("DEBOUNCE", "Jeda tunggu sebelum membalas (detik)", v_float(0, 60)),
            ("MAX_CHARS", "Panjang maksimal balasan (huruf)", v_int(40, 2000)), ("TTS_VOICE", "Suara TTS (mis. id-ID-GadisNeural)", v_text)]
SECRETS = [("TELEGRAM_TOKEN", "Token bot Telegram", lambda s: bool(re.fullmatch(r"\d{6,}:[A-Za-z0-9_-]{30,}", s)), "format: 123456789:AA... (dari @BotFather)"),
           ("API_KEY", "Kunci API AI utama (Gemini/Claude/dll.)", lambda s: len(s) >= 20 and " " not in s, "terlalu pendek atau mengandung spasi"),
           ("STT_API_KEY", "Kunci Groq/OpenAI untuk mendengar suara (opsional)", lambda s: len(s) >= 20 and " " not in s, "terlalu pendek atau mengandung spasi")]


def offer_restart(d: Path) -> None:
    if confirm("Restart bot sekarang agar perubahan berlaku?", True):
        print(bot_stop()); time.sleep(1); print(bot_start(d))


def menu_fitur(d: Path) -> None:
    envp, changed = d / ".env", False
    while True:
        env = parse_env(envp) if envp.exists() else {}
        src = bot_source(d)
        clear(); title_bar("Fitur: aktifkan / matikan")
        for i, (key, label, opts, feat, default) in enumerate(TOGGLES, 1):
            cur = env.get(key, default)
            shown = paint("31" if cur in OFF_VALUES else "32", cur) + ("" if key in env else paint("2", " (bawaan)"))
            miss = "" if (feat is None or re.search(rf"def {feat}\b", src)) else paint("33", "  ← belum terpasang di bot.py")
            print(f"  {i}  {label:<36} {shown}{miss}")
        print("  0  Kembali\n")
        c = ask("Nomor untuk mengganti nilainya> ")
        if c in ("", "0"):
            break
        if c.isdigit() and 1 <= int(c) <= len(TOGGLES):
            key, label, opts, _, default = TOGGLES[int(c) - 1]
            cur = env.get(key, default)
            nxt = opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else opts[0]
            env_set(envp, key, nxt)
            changed = True
    if changed:
        offer_restart(d)


def menu_setelan(d: Path) -> None:
    envp, changed = d / ".env", False
    while True:
        env = parse_env(envp) if envp.exists() else {}
        clear(); title_bar("Pengaturan & kunci")
        for i, (key, label, _) in enumerate(SETTINGS, 1):
            print(f"  {i:>2}  {label:<44} {env.get(key, paint('2', '(bawaan)'))}")
        base = len(SETTINGS)
        print(paint("2", "  ──── rahasia (nilai tidak pernah ditampilkan) ────"))
        for j, (key, label, _, _) in enumerate(SECRETS, 1):
            print(f"  {base + j:>2}  {label:<44} " + (paint("32", "terisi") if env.get(key) else paint("31", "kosong")))
        print("   0  Kembali\n")
        c = ask("Nomor yang mau diubah> ")
        if c in ("", "0"):
            break
        if not c.isdigit():
            continue
        n = int(c)
        if 1 <= n <= base:
            key, label, val = SETTINGS[n - 1]
            new = ask(f"{label}\nNilai baru (kosong = batal)> ")
            if not new:
                continue
            ok, why = val(new)
            if not ok:
                print(paint("31", f"Ditolak: {why}")); time.sleep(1.2); continue
            env_set(envp, key, new); changed = True
            print(paint("32", "Tersimpan.")); time.sleep(0.6)
        elif base < n <= base + len(SECRETS):
            key, label, val, why = SECRETS[n - base - 1]
            try:
                new = getpass.getpass(f"{label}\nTempel nilai baru (tidak terlihat; kosong = batal)> ").strip()
            except (EOFError, KeyboardInterrupt):
                raise Keluar
            if not new:
                continue
            if not val(new):
                print(paint("31", f"Ditolak: {why}")); time.sleep(1.5); continue
            env_set(envp, key, new); changed = True
            print(paint("32", "Tersimpan (tidak ditampilkan).")); time.sleep(0.8)
    if changed:
        offer_restart(d)


def menu_kontrol(d: Path) -> None:
    while True:
        clear(); title_bar("Kontrol bot")
        print("  " + state_line(d) + "\n")
        print("  1  Mulai bot\n  2  Hentikan bot\n  3  Restart bot\n  4  Lihat log (40 baris terakhir, lalu mengikuti)\n  0  Kembali\n")
        c = ask("Pilih> ")
        if c in ("", "0"):
            return
        if c == "1":
            print(bot_start(d))
        elif c == "2":
            if confirm("Hentikan bot?"):
                print(bot_stop())
        elif c == "3":
            print(bot_stop()); time.sleep(1); print(bot_start(d))
        elif c == "4":
            follow_log(d / "luna.log"); continue
        else:
            continue
        pause()


def show(checks: list[Check], title: str) -> None:
    clear(); title_bar(title); render(checks)


def state_line(d: Path) -> str:
    pids = bot_processes()
    dot = paint("32", "●") if pids else paint("31", "●")
    parts = [f"{dot} " + (f"berjalan (PID {pids[0]})" if pids else "mati")]
    if have_tmux():
        parts.append("tmux luna: " + ("aktif" if tmux_alive() else "tidak ada"))
    lp = d / "luna.log"
    if lp.exists():
        parts.append("log " + human_age(time.time() - lp.stat().st_mtime) + " lalu")
    return "Bot  : " + " · ".join(parts)


def repo_line(d: Path) -> str:
    top = repo_root(d)
    if top:
        _, br, _ = git(top, "rev-parse", "--abbrev-ref", "HEAD")
        _, rv, _ = git(top, "describe", "--tags", "--always")
        return "Repo : " + (f"rilis {rv}" if br == "HEAD" else f"{br} @ {rv}")
    return "Repo : bukan repo git"


def pkg_version(name: str) -> str:
    try:
        from importlib.metadata import version
        return version(name)
    except Exception:
        return "belum terpasang"


def info_page(d: Path | None) -> list[Check]:
    g = "Info"
    out = [Check(g, "OpsDeck", "info", f"v{VERSION} | {Path(__file__).resolve()}"),
           Check(g, "Versi terbaru", "info", latest_version() or "belum bisa dicek"),
           Check(g, "Python", "info", f"{platform.python_version()} | {sys.executable}"),
           Check(g, "Paket", "info", f"python-telegram-bot {pkg_version('python-telegram-bot')}, httpx {pkg_version('httpx')}, edge-tts {pkg_version('edge-tts')}")]
    if d:
        src = bot_source(d)
        out.append(Check(g, "Folder bot", "info", str(d)))
        out.append(Check(g, "Fitur di bot.py", "info", ", ".join(label for fn, label in FEATURES if re.search(rf"def {fn}\b", src)) or "-"))
        out.append(Check(g, "Konfigurasi OpsDeck", "info", f"{CFG_PATH} ({'ada' if CFG_PATH.exists() else 'belum ada'})"))
    out.append(Check(g, "Bantuan", "info", "opsdeck --help | opsdeck scan | opsdeck update --pull | opsdeck backup"))
    return out


def menu_main(args) -> int:
    d = find_bot_dir(args.dir)
    if not d:
        top = find_repo(args.dir)
        if top and changed_files(top, "D"):
            render(restore_deleted(top))
            d = find_bot_dir(str(top))
    if not d:
        print(paint("33", "Bot belum terpasang di perangkat ini. Memulai pemasang..."))
        return run_setup(args)
    ok_env, miss_env = env_ready(d)
    if not ok_env and not getattr(args, "_from_menu", False) and confirm(paint("33", f"Pengaturan belum lengkap ({', '.join(miss_env)}). Lanjutkan pemasang sekarang?"), True):
        return run_setup(args)
    cfg = cfg_load()
    items = [("1", "Status perangkat"), ("2", "Cek jaringan"), ("3", "Kesehatan bot"), ("4", "Dasbor langsung"), None,
             ("5", "Kontrol bot (mulai / hentikan / restart / log)"), ("6", "Fitur: aktifkan / matikan"), ("7", "Pengaturan & kunci"),
             ("8", "Cadangan memori"), None, ("9", "Update (bot + opsdeck)"), ("10", "Cek STB (SSH)"), ("11", "Pindai sebelum upload ke GitHub"),
             ("12", "Laporan Markdown"), ("13", "Info & bantuan"), None,
             ("14", "Pemasangan: setup / lanjutkan pengisian"), ("15", "Pulihkan berkas terhapus"), ("16", "Rapikan folder"), ("17", "Simpan versi ke backup/"),
             ("18", "Cek provider & model (aktif/limit/cooldown)"), ("19", "Lihat / ubah persona"), ("20", "Pengaturan tmux & jalur run"), ("21", "Rilis: commit, push, tag, GitHub release"), None, ("0", "Keluar")]
    while True:
        try:
            clear(); title_bar("menu utama")
            print("  " + state_line(d)); print("  " + repo_line(d)); print("  " + version_line() + "\n")
            for it in items:
                print(paint("2", "  " + "─" * 30) if it is None else f"  {it[0]:>2}  {it[1]}")
            c = ask("\nPilih> ")
            if c in ("0", "q", "keluar"):
                return 0
            if c == "1": show(check_system(), "Status perangkat"); pause()
            elif c == "2": print("Mengukur..."); show(check_net(), "Jaringan"); pause()
            elif c == "3": show(check_bot(d), "Kesehatan bot"); pause()
            elif c == "4":
                try:
                    while True:
                        clear(); title_bar("dasbor langsung (Ctrl+C untuk kembali)")
                        render(check_system() + check_bot(d)); time.sleep(5)
                except KeyboardInterrupt:
                    pass
            elif c == "5": menu_kontrol(d)
            elif c == "6": menu_fitur(d)
            elif c == "7": menu_setelan(d)
            elif c == "8": show(do_backup(d, 14), "Cadangan memori"); pause()
            elif c == "9":
                print("Memeriksa GitHub...")
                checks, changed = check_update(d)
                show(checks, "Update")
                print("  " + version_line(force=True))
                if any(x.level == "warn" and x.name == "Status" for x in checks) and confirm("\nPerbarui sekarang?", True):
                    checks, changed = check_update(d, pull=True); show(checks, "Update")
                    if f"{BOT_SUBDIR}/requirements.txt" in changed and confirm("requirements.txt berubah. Pasang paket baru?", True):
                        subprocess.run([cfg_load().get("python") or sys.executable, "-m", "pip", "install", "-r", str(d / "requirements.txt")])
                    if changed:
                        top = repo_root(d)
                        render(install_launcher(str(d), top / "opsdeck.py"))
                        offer_restart(d)
                pause()
            elif c == "10":
                host = ask(f"Alamat STB [{cfg.get('stb_host', '')}]> ") or cfg.get("stb_host", "")
                if not host:
                    continue
                user = ask(f"User SSH [{cfg.get('stb_user', 'root')}]> ") or cfg.get("stb_user", "root")
                cfg.update({"stb_host": host, "stb_user": user}); cfg_save(cfg)
                print("Menyambung..."); show(check_stb(host, user, 22, "pacarai"), "STB"); pause()
            elif c == "11":
                rt = repo_root(d) or d
                show(scan_files(rt), "Pindai sebelum upload ke GitHub")
                if (rt / ".git").exists() and not (rt / ".git" / "hooks" / "pre-commit").exists() and confirm("\nPasang pre-commit hook agar commit berisi rahasia otomatis ditolak?", True):
                    print(install_hook(rt).detail)
                pause()
            elif c == "12":
                checks = check_system() + check_net() + check_bot(d)
                path = Path(f"opsdeck-report-{dt.datetime.now():%Y%m%d-%H%M}.md")
                path.write_text(to_markdown(checks), encoding="utf-8")
                show(checks, "Laporan"); print(f"\nLaporan disimpan: {path.resolve()}"); pause()
            elif c == "13": show(info_page(d), "Info & bantuan"); pause()
            elif c == "14":
                args._from_menu = True
                run_setup(args)
                pause()
            elif c == "15":
                top = repo_root(d)
                clear(); title_bar("Pulihkan berkas")
                render(restore_deleted(top) if top else [Check("Pulihkan", "Repo", "fail", "bukan repo git")]); pause()
            elif c == "16":
                clear(); title_bar("Rapikan folder")
                res = apply_tidy(d)
                render(res)
                args.dir = None
                d = find_bot_dir(None) or d
                pause()
            elif c == "17":
                ver = ask("Nama versi (mis. 1.2)> ")
                if ver:
                    show(do_snapshot(d, ver, ask("Catatan singkat perubahan (boleh kosong)> ")), "Simpan versi")
                    pause()
            elif c == "18":
                check_providers_menu(d)
            elif c == "19":
                menu_persona(d)
            elif c == "20":
                menu_tmux(d)
            elif c == "21":
                clear(); title_bar("Rilis ke GitHub")
                render(publish(d)); pause()
        except KeyboardInterrupt:
            print(); continue


NUMBER_CMDS = {1: "status", 2: "net", 3: "bot", 4: "watch", 8: "backup", 9: "update", 11: "scan", 12: "report", 14: "setup", 15: "restore", 16: "rapikan", 21: "publish"}


def run_number(n: int, args) -> int:
    """Nomor menu sebagai jalan pintas: 'opsdeck 11' sama dengan 'opsdeck scan'."""
    if n in NUMBER_CMDS:
        base = (["--dir", args.dir] if args.dir else []) + (["--json"] if args.json else []) + (["--color"] if args.color else []) + (["--no-color"] if args.no_color else [])
        return main([NUMBER_CMDS[n]] + base)
    d = find_bot_dir(args.dir)
    if n in (5, 6, 7, 13) and not d:
        print(paint("33", "bot.py tidak ditemukan. Jalankan dari folder bot, atau pakai: opsdeck --dir FOLDER"))
        return 1
    if n == 5:
        menu_kontrol(d)
    elif n == 6:
        menu_fitur(d)
    elif n == 7:
        menu_setelan(d)
    elif n in (18, 19, 20) and d:
        {18: check_providers_menu, 19: menu_persona, 20: menu_tmux}[n](d)
    elif n == 10:
        cfg = cfg_load()
        host = ask(f"Alamat STB [{cfg.get('stb_host', '')}]> ") or cfg.get("stb_host", "")
        if not host:
            return 1
        user = ask(f"User SSH [{cfg.get('stb_user', 'root')}]> ") or cfg.get("stb_user", "root")
        cfg.update({"stb_host": host, "stb_user": user})
        cfg_save(cfg)
        return emit(args, check_stb(host, user, 22, "pacarai"), "STB")
    elif n == 13:
        return emit(args, info_page(d), "info")
    elif n == 17:
        if not d:
            print(paint("33", "bot.py tidak ditemukan."))
            return 1
        ver = ask("Nama versi (mis. 1.2)> ")
        return emit(args, do_snapshot(d, ver, ask("Catatan singkat (boleh kosong)> ")), "versi") if ver else 1
    else:
        print("Nomor menu yang tersedia: 1 sampai 21")
        return 1
    return 0


# ----------------------------------------------------------------- pemasang (setup), versi, rapikan, update sendiri
GITIGNORE_TEXT = """# --- rahasia & data pribadi: JANGAN PERNAH di-commit ---
.env
.env.lama-*
*.db
*.sqlite*
*.log
cadangan/
backups/
laporan/
persona.txt
persona.txt.lama-*
.opsdeck.json
opsdeck-report-*.md
*.pem
*.key
id_rsa*

# --- salinan & sampah lokal ---
arsip-lokal/
*.bak
*.bak-*
*.lama
__pycache__/
venv/
.venv/
"""


def is_termux() -> bool:
    return "com.termux" in os.environ.get("PREFIX", "")


def placeholder(v: str) -> bool:
    return (not v) or v.lower().startswith(("isi_", "isi ", "isi-")) or v in ("isi", "xxx")


def env_ready(d: Path) -> tuple[bool, list[str]]:
    envp = d / ".env"
    if not envp.exists():
        return False, [".env belum ada"]
    env = parse_env(envp)
    miss = []
    if not re.fullmatch(TOKEN_RE, env.get("TELEGRAM_TOKEN", "")):
        miss.append("TELEGRAM_TOKEN")
    if not env.get("OWNER_ID", "").isdigit():
        miss.append("OWNER_ID")
    key = env.get("API_KEY", "") or env.get("ANTHROPIC_API_KEY", "")
    if placeholder(key) or (len(key) < 20 and "localhost" not in env.get("BASE_URL", "")):
        miss.append("API_KEY")
    if placeholder(env.get("MODEL", "")):
        miss.append("MODEL")
    return not miss, miss


def step(n: int, total: int, text: str) -> None:
    print("\n" + paint("1;36", f"[{n}/{total}] {text}"))
    print(paint("2", "─" * 64))


def run_live(cmd: list[str], env: dict | None = None, cwd: Path | None = None) -> int:
    print(paint("2", "$ " + " ".join(shlex.quote(c) for c in cmd)))
    try:
        return subprocess.run(cmd, env={**os.environ, **(env or {})}, cwd=cwd).returncode
    except OSError as e:
        print(paint("31", f"gagal menjalankan: {e}"))
        return 127


def open_url(url: str) -> None:
    for tool in ("termux-open-url", "xdg-open"):
        if shutil.which(tool):
            subprocess.run([tool, url], capture_output=True)
            return


def where_to_get(url: str, lines: list[str]) -> None:
    for ln in lines:
        print("  " + ln)
    print("  Tautan: " + paint("4;36", url))
    if (shutil.which("termux-open-url") or shutil.which("xdg-open")) and confirm("  Buka tautan itu sekarang?", False):
        open_url(url)


def ask_secret(label: str, validator, why: str, tries: int = 3) -> str | None:
    for _ in range(tries):
        try:
            v = getpass.getpass(f"{label}\n  Tempel di sini (tidak terlihat; kosong = lewati)> ").strip()
        except (EOFError, KeyboardInterrupt):
            raise Keluar
        if not v:
            return None
        if validator(v):
            return v
        print(paint("31", f"  Ditolak: {why}"))
    return None


# ---- lokasi, paket, clone, dependensi
def ensure_storage() -> bool:
    st = Path.home() / "storage"
    if (st / "downloads").exists():
        return True
    print("Izin penyimpanan belum diberikan. Menjalankan termux-setup-storage: ketuk 'Izinkan' pada dialog Android.")
    if shutil.which("termux-setup-storage"):
        subprocess.run(["termux-setup-storage"])
    for _ in range(30):
        if (st / "downloads").exists():
            print(paint("32", "Izin penyimpanan aktif."))
            return True
        time.sleep(2)
    print(paint("33", "Izin belum diberikan. Pilih lokasi lain, atau ulangi setelah mengizinkan di pengaturan Android."))
    return False


def choose_location() -> Path:
    cwd = Path.cwd()
    if is_termux():
        opts = [("Rumah Termux  ~/Pacar-AI  (disarankan: cepat, izin file lengkap)", Path.home() / "Pacar-AI"),
                ("Penyimpanan HP, folder Download  (terlihat di file manager; lebih lambat, tanpa chmod)", Path.home() / "storage" / "downloads" / "Pacar-AI")]
    else:
        opts = [("Folder rumah  ~/Pacar-AI  (disarankan)", Path.home() / "Pacar-AI"), ("/opt/pacar-ai  (server; butuh hak root)", Path("/opt/pacar-ai"))]
    opts += [(f"Folder saat ini  {cwd / 'Pacar-AI'}", cwd / "Pacar-AI"), ("Lokasi lain (ketik sendiri)", None)]
    print(f"Folder tempat OpsDeck dijalankan: {cwd}\nBot akan dipasang di folder baru. Pilih lokasinya:\n")
    for i, (label, _) in enumerate(opts, 1):
        print(f"  {i}  {label}")
    while True:
        c = ask("\nPilih nomor> ")
        if not (c.isdigit() and 1 <= int(c) <= len(opts)):
            continue
        path = opts[int(c) - 1][1]
        if path is None:
            raw = ask("Ketik jalur folder> ")
            if not raw:
                continue
            path = Path(raw).expanduser()
        if is_termux() and (Path.home() / "storage") in path.parents and not ensure_storage():
            continue
        path = Path(os.path.abspath(path))
        if confirm(f"Pasang di {path} ?", True):
            return path


def install_system_packages() -> bool:
    want = ["git", "tmux", "ffmpeg"]
    missing = [x for x in want if not shutil.which(x)]
    no_venv = (not is_termux()) and importlib_missing("ensurepip")
    if not missing and not no_venv:
        print(paint("32", "Paket sistem sudah lengkap (git, tmux, ffmpeg)."))
        return True
    print("Perlu dipasang: " + ", ".join(missing + (["python3-venv"] if no_venv else [])))
    if not confirm("Pasang sekarang?", True):
        print(paint("33", "Dilewati. Pasang manual lalu jalankan lagi bila ada yang gagal."))
        return False
    if is_termux():
        return run_live(["pkg", "install", "-y"] + missing) == 0
    pm = shutil.which("apt-get")
    if not pm:
        print(paint("33", "Pengelola paket otomatis hanya untuk apt (Debian/Ubuntu/Armbian). Pasang manual: " + ", ".join(missing)))
        return False
    pre = [] if (hasattr(os, "geteuid") and os.geteuid() == 0) else (["sudo"] if shutil.which("sudo") else None)
    if pre is None:
        print(paint("33", "Butuh hak root. Jalankan sebagai root atau pasang manual: apt-get install -y " + " ".join(missing + ["python3-venv"])))
        return False
    run_live(pre + ["apt-get", "update"])
    return run_live(pre + ["apt-get", "install", "-y"] + missing + ["python3-venv", "python3-pip"]) == 0


def importlib_missing(name: str) -> bool:
    import importlib.util
    try:
        return importlib.util.find_spec(name) is None
    except (ImportError, ValueError):
        return True


def clone_repo(repo: str, root: Path) -> Path | None:
    if (root / ".git").exists():
        print(paint("33", "Folder itu sudah berisi repo; memakai yang ada."))
        if changed_files(root, "D"):
            render(restore_deleted(root))
        return find_bot_dir(str(root))
    if root.exists() and any(root.iterdir()):
        print(paint("31", "Folder tujuan tidak kosong dan bukan repo bot. Pilih folder lain."))
        return None
    root.parent.mkdir(parents=True, exist_ok=True)
    if run_live(["git", "clone", repo, str(root)]) != 0:
        print(paint("31", "Gagal mengunduh. Periksa internet. Repo private? Gunakan Personal Access Token GitHub sebagai password."))
        return None
    d = find_bot_dir(str(root))
    if not d:
        print(paint("31", f"Repo terunduh tetapi {BOT_SUBDIR}/bot.py tidak ditemukan."))
    return d


def version_key(name: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", name)) or (0,)


def list_backup_versions(d: Path) -> list[str]:
    base = d / "backup"
    if not base.is_dir():
        return []
    return sorted((p.name for p in base.iterdir() if p.is_dir() and (p / "bot.py").exists()), key=version_key, reverse=True)


def choose_version(root: Path, d: Path) -> Path:
    _, tags, _ = git(root, "tag", "--sort=-v:refname")
    tagl, snaps = tags.splitlines() if tags else [], list_backup_versions(d)
    if not tagl and not snaps:
        return d
    opts = [("Terbaru (cabang main)  [disarankan]", ("main", ""))] + [(f"Rilis {t}", ("tag", t)) for t in tagl] + \
           [(f"Salinan lama {s}  (folder backup/, menimpa bot.py)", ("snap", s)) for s in snaps]
    print("Versi bot yang ingin dipasang:\n")
    for i, (label, _) in enumerate(opts, 1):
        print(f"  {i}  {label}")
    while True:
        c = ask("\nPilih nomor (Enter = terbaru)> ") or "1"
        if c.isdigit() and 1 <= int(c) <= len(opts):
            break
    kind, val = opts[int(c) - 1][1]
    if kind == "tag":
        run_live(["git", "-C", str(root), "checkout", "-q", val])
        print(paint("33", f"Terkunci di rilis {val}. Untuk kembali mengikuti terbaru: git checkout main"))
    elif kind == "snap":
        shutil.copy2(d / "backup" / val / "bot.py", d / "bot.py")
        print(paint("33", f"bot.py diganti dengan salinan {val}. Menu Update akan menolak menarik sampai kamu kembali: git checkout -- {BOT_SUBDIR}/bot.py"))
    return find_bot_dir(str(root)) or d


def install_python_deps(d: Path) -> str | None:
    req = d / "requirements.txt"
    if not req.exists():
        print(paint("33", "requirements.txt tidak ada; dilewati."))
        return sys.executable
    if is_termux():
        py = sys.executable
        env = {k: "1" for k in ("AIOHTTP_NO_EXTENSIONS", "MULTIDICT_NO_EXTENSIONS", "YARL_NO_EXTENSIONS", "FROZENLIST_NO_EXTENSIONS", "PROPCACHE_NO_EXTENSIONS")}
    else:
        venv = d / "venv"
        if not (venv / "bin" / "python").exists() and run_live([sys.executable, "-m", "venv", str(venv)]) != 0:
            print(paint("31", "Gagal membuat venv (pasang python3-venv)."))
            return None
        py, env = str(venv / "bin" / "python"), {}
    if run_live([py, "-m", "pip", "install", "-r", str(req)], env=env) == 0:
        return py
    print(paint("33", "Pemasangan sekaligus gagal; mencoba satu per satu agar paket opsional (mis. edge-tts) tidak menghalangi."))
    failed = []
    for line in req.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#") and run_live([py, "-m", "pip", "install", line.strip()], env=env) != 0:
            failed.append(line.strip())
    if failed:
        print(paint("33", "Gagal terpasang: " + ", ".join(failed) + (" (suara Edge TTS tidak aktif; bot tetap jalan)" if all("edge" in f for f in failed) else "")))
    return py if not [f for f in failed if "edge" not in f] else None


# ---- pengisian .env berpemandu + uji model Gemini
def http_call(method: str, url: str, key: str, payload: dict | None = None, timeout: float = 25) -> tuple[int, dict]:
    req = urllib.request.Request(url, method=method, data=None if payload is None else json.dumps(payload).encode(),
                                 headers={"x-goog-api-key": key, "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except (ValueError, OSError):
            return e.code, {}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return 0, {"error": {"message": str(e)}}


def pick_candidates(names: list[str], limit: int = 8) -> list[str]:
    skip = ("tts", "image", "embedding", "live", "audio", "transcribe", "translate", "robotics", "omni", "computer", "aqa", "imagen", "veo")
    ok = [n for n in names if n.startswith("gemini") and not any(k in n for k in skip)]

    def key(n: str):
        ver = tuple(-int(x) for x in re.findall(r"\d+", n.split("-latest")[0])[:3]) or (0,)
        return (not n.endswith("-latest"), "flash" not in n, "lite" in n, ver)
    return sorted(ok, key=key)[:limit]


def probe_model(key: str, model: str) -> tuple[str, bool, str, float]:
    t0 = time.perf_counter()
    code, body = http_call("POST", f"{GEMINI_BASE}/v1beta/models/{model}:generateContent", key,
                           {"contents": [{"parts": [{"text": "Balas hanya dengan satu kata: OK"}]}], "generationConfig": {"maxOutputTokens": 200, "temperature": 0}})
    sec = time.perf_counter() - t0
    if code == 200 and body.get("candidates"):
        return model, True, "merespons", sec
    note = {429: "kuota habis (batas gratis)", 503: "sedang sibuk", 404: "tidak tersedia", 400: "ditolak (400)", 401: "kunci ditolak", 403: "tidak diizinkan", 0: "jaringan gagal"}.get(code, f"kode {code}")
    return model, False, note, sec


def manual_model() -> tuple[str, list[str]] | None:
    for _ in range(3):
        m = ask("Ketik nama model manual (mis. gemini-flash-latest; kosong = lewati)> ")
        if not m:
            return None
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]{2,}", m):
            return m, []
        print(paint("31", "Nama model tidak valid (huruf, angka, titik, minus; tanpa spasi)."))
    return None


def choose_models(key: str) -> tuple[str, list[str]] | None:
    print("Mengambil daftar model dan mengujinya (tiap uji memakai 1 permintaan dari jatah gratis)...")
    code, body = http_call("GET", f"{GEMINI_BASE}/v1beta/models?pageSize=200", key)
    if code in (400, 401, 403):
        print(paint("31", "Kunci API ditolak oleh Google. Periksa salinannya."))
        return None
    names = [m["name"].split("/", 1)[1] for m in body.get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])] if code == 200 else []
    cands = pick_candidates(names)
    if not cands:
        print(paint("33", f"Daftar model tidak bisa diambil (kode {code})."))
        return manual_model()
    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        res = list(ex.map(lambda m: probe_model(key, m), cands))
    print()
    selectable = []
    for i, (m, ok, note, sec) in enumerate(res, 1):
        is_busy = (not ok) and ("sibuk" in note.lower())
        if ok:
            mark = paint("32", "✔")
            selectable.append(i)
        elif is_busy:
            mark = paint("33", "⚠")
            selectable.append(i)
        else:
            mark = paint("31", "✘")
        print(f"  {i}  {m:<34} {mark} {note}" + (f"  {sec:.1f} dtk" if ok else ""))
    if not selectable:
        print(paint("33", "\nTidak ada model yang merespons atau sibuk (kuota habis / jaringan gagal). Coba lagi nanti lewat menu 7."))
        return manual_model()
    while True:
        raw = ask("\nPilih nomor model (boleh banyak, pisah spasi atau koma). Pertama = utama, sisanya cadangan.\n"
                  "Enter = semua yang ✔ / ⚠ (sibuk)> ")
        picks = [int(x) for x in re.split(r"[,\s]+", raw) if x.isdigit()] if raw else selectable
        if picks and all(p in selectable for p in picks):
            break
        print(paint("31", "Pilih hanya nomor yang bertanda ✔ atau ⚠ (sibuk)."))
    chosen = [res[p - 1][0] for p in dict.fromkeys(picks)]
    return chosen[0], chosen[1:]


def rotate_env(d: Path) -> None:
    envp = d / ".env"
    if envp.exists():
        new = d / f".env.lama-{dt.datetime.now():%Y%m%d-%H%M%S}"
        envp.rename(new)
        print(f"→ .env lama disimpan sebagai {new.name} (tidak ikut ke GitHub)")


def guided_env(d: Path) -> None:
    envp, ex = d / ".env", d / ".env.example"
    if not envp.exists():
        if ex.exists():
            shutil.copy(ex, envp)
            print(f".env dibuat dari {ex.name}")
        else:
            envp.write_text("", encoding="utf-8")
        try:
            envp.chmod(0o600)
        except OSError:
            pass
    env = parse_env(envp)

    print(paint("1", "\n① Token bot Telegram"))
    if re.fullmatch(TOKEN_RE, env.get("TELEGRAM_TOKEN", "")):
        print(paint("32", "  ✔ sudah terisi, dilewati"))
    else:
        where_to_get(LINK_BOTFATHER, ["Di Telegram buka @BotFather, kirim /newbot, lalu ikuti petunjuknya.",
                                      "Username bot harus berakhiran 'bot'. BotFather akan mengirim token berbentuk 123456789:AAE...",
                                      "Salin token itu."])
        v = ask_secret("Token bot Telegram", lambda s: bool(re.fullmatch(TOKEN_RE, s)), "format tidak sesuai (angka:huruf-angka, tanpa spasi)")
        if v:
            env_set(envp, "TELEGRAM_TOKEN", v)
            print(paint("32", "  Tersimpan (tidak ditampilkan)."))

    print(paint("1", "\n② ID Telegram-mu"))
    if env.get("OWNER_ID", "").isdigit():
        print(paint("32", "  ✔ sudah terisi, dilewati"))
    else:
        where_to_get(LINK_USERINFO, ["Buka @userinfobot di Telegram lalu tekan Start.", "Salin angka di baris 'Id'.", "Hanya ID ini yang boleh mengobrol dengan bot-mu."])
        for _ in range(3):
            v = ask("  ID Telegram (angka; kosong = lewati)> ")
            if not v:
                break
            if v.isdigit():
                env_set(envp, "OWNER_ID", v)
                print(paint("32", "  Tersimpan."))
                break
            print(paint("31", "  Ditolak: harus angka saja."))

    print(paint("1", "\n③ Nama dan panggilan"))
    env = parse_env(envp)
    for key, label, default in (("NAMA_AI", "Nama AI", "Luna"), ("PANGGILAN", "Panggilan untukmu (cara dia menyebutmu)", "kamu")):
        cur = env.get(key, default)
        v = ask(f"  {label} [{cur}]> ")
        env_set(envp, key, v or cur)

    print(paint("1", "\n④ Kunci API AI (Gemini)"))
    env = parse_env(envp)
    if env.get("PROVIDER", "gemini") == "gemini" and not placeholder(env.get("API_KEY", "")) and len(env.get("API_KEY", "")) >= 20 and not confirm("  Kunci sudah ada. Uji ulang dan pilih model?", False):
        print(paint("32", "  ✔ dilewati"))
        return
    print("  Disarankan Gemini (ada jatah gratis). Penyedia lain bisa diatur nanti lewat menu 7.")
    if ask("  Pakai Gemini sekarang? [Y/n]> ").lower() in ("n", "t", "tidak"):
        print("  Dilewati. Isi PROVIDER, API_KEY, dan MODEL nanti lewat menu 7.")
        return
    where_to_get(LINK_GEMINI, ["Buka Google AI Studio dan masuk dengan akun Google.", "Pilih 'Create API key' lalu salin kuncinya.", "Kunci gratis punya batas pemakaian harian per model."])
    for _ in range(3):
        key = ask_secret("Kunci API Gemini", lambda s: len(s) >= 20 and " " not in s, "terlalu pendek atau mengandung spasi")
        if not key:
            return
        res = choose_models(key)
        if res is None:
            continue
        main_model, fallbacks = res
        env_set(envp, "PROVIDER", "gemini")
        env_set(envp, "API_KEY", key)
        env_set(envp, "MODEL", main_model)
        env_set(envp, "FALLBACK_MODELS", ",".join(fallbacks))
        print(paint("32", f"  Tersimpan: model utama {main_model}" + (f", cadangan {', '.join(fallbacks)}" if fallbacks else "")))
        break

    print(paint("1", "\n⑤ Persona (opsional)"))
    pfile = d / "persona.txt"
    env = parse_env(envp)
    nama = env.get("NAMA_AI", "Luna")
    panggilan = env.get("PANGGILAN", "kamu")
    print("  Contoh singkat:\n" + paint("2", "  " + SHORT_PERSONA_EXAMPLE.format(nama=nama, panggilan=panggilan).strip().replace("\n", "\n  ")))
    print("  1 = pakai yang ada / bawaan Luna (skip)   2 = pakai contoh singkat di atas   3 = tulis sendiri")
    pc = ask("  Pilih [1]> ") or "1"
    if pc == "2":
        pfile.write_text(SHORT_PERSONA_EXAMPLE.format(nama=nama, panggilan=panggilan), encoding="utf-8")
        print(paint("32", "  persona.txt dibuat dari contoh singkat."))
    elif pc == "3":
        print("  Ketik persona baris demi baris, akhiri dengan baris: SELESAI")
        plines = []
        while True:
            ln = ask("  ")
            if ln == "SELESAI":
                break
            plines.append(ln)
        if plines:
            pfile.write_text("\n".join(plines).strip() + "\n", encoding="utf-8")
            print(paint("32", "  persona.txt disimpan."))
    elif not pfile.exists() and (d / "persona.example.txt").exists():
        shutil.copy(d / "persona.example.txt", pfile)
        print("  persona.txt dibuat dari bawaan (Luna).")


def install_boot() -> str:
    bootdir = Path.home() / ".termux" / "boot"
    bootdir.mkdir(parents=True, exist_ok=True)
    f = bootdir / "luna.sh"
    f.write_text("#!/data/data/com.termux/files/usr/bin/sh\ntermux-wake-lock\n" + f'"{sys.executable}" "{Path(__file__).resolve()}" start\n', encoding="utf-8")
    f.chmod(0o755)
    return f"skrip auto-start dibuat: {f}. Pasang aplikasi Termux:Boot (F-Droid) dan buka sekali."


def finish_setup(d: Path) -> None:
    root = repo_root(d) or d
    script = root / "opsdeck.py"
    for c in install_launcher(str(d), script if script.exists() else None):
        print(f"  {badge(c.level)} {c.name}: {c.detail}")
    if not (d / "persona.txt").exists() and (d / "persona.example.txt").exists():
        shutil.copy(d / "persona.example.txt", d / "persona.txt")
        print("  persona.txt dibuat dari contoh (ubah sesukamu)")
    ok, miss = env_ready(d)
    if not ok:
        print(paint("33", f"\nBelum lengkap: {', '.join(miss)}. Lanjutkan kapan saja: opsdeck, lalu menu 14 atau 7."))
        return
    cfg = cfg_load()
    if have_tmux():
        cfg["use_tmux"] = confirm("\nGunakan tmux untuk menjalankan bot di background? (pilih 'n' jika di STB / ingin tanpa tmux)", True)
    else:
        cfg["use_tmux"] = False
    cfg_save(cfg)
    write_run_script(d, cfg.get("python"))
    print(f"  skrip jalankan disesuaikan ke: {d.resolve()}")
    if confirm("\nNyalakan bot sekarang?", True):
        print("  " + bot_start(d))
    if is_termux() and confirm("Pasang auto-start setelah HP restart (butuh aplikasi Termux:Boot)?", False):
        print("  " + install_boot())
    print(paint("1;32", "\nSelesai. Ketik 'opsdeck' untuk membuka menu. Kirim pesan ke bot-mu di Telegram, lalu /status."))


def run_setup(args) -> int:
    repo = getattr(args, "repo", None) or REPO_URL
    skip = getattr(args, "skip_install", False)
    clear()
    title_bar("pemasang")
    d = find_bot_dir(getattr(args, "dir", None))
    if d:
        ok, miss = env_ready(d)
        if ok:
            print(paint("32", "✔ Sudah terpasang dan terisi lengkap: ") + str(d))
            print("\n  1  Buka menu OpsDeck (disarankan)\n  2  Perbarui OpsDeck / tools saja\n  3  Ulangi pengisian .env dari awal (.env lama disimpan dengan nama baru)\n  0  Keluar\n")
            c = ask("Pilih> ") or "1"
            if c == "2":
                render(self_update())
            elif c == "3":
                rotate_env(d)
                guided_env(d)
                finish_setup(d)
            elif c == "1":
                return 0 if getattr(args, "_from_menu", False) else menu_main(args)
            return 0
        print(paint("33", f"Pemasangan ditemukan di {d}, tetapi belum lengkap: {', '.join(miss)}.\nMelanjutkan dari pengisian .env (langkah yang sudah selesai dilewati)."))
        guided_env(d)
        finish_setup(d)
        return 0
    total = 6
    step(1, total, "Lokasi pemasangan")
    while True:
        root = choose_location()
        if not skip:
            step(2, total, "Paket sistem (git, tmux, ffmpeg)")
            install_system_packages()
        step(3, total, "Mengunduh bot dari GitHub")
        d = clone_repo(repo, root)
        if d:
            break
        if not confirm("Coba lokasi lain?", True):
            return 1
        step(1, total, "Lokasi pemasangan")
    d = choose_version(repo_root(d) or root, d)
    step(4, total, "Memasang kebutuhan Python")
    if skip:
        print("Dilewati (--skip-install).")
        py = sys.executable
    else:
        py = install_python_deps(d)
        if not py:
            print(paint("31", "Pemasangan Python belum berhasil. Perbaiki lalu jalankan: opsdeck setup"))
            return 1
    cfg = cfg_load()
    cfg.update({"dir": str(d), "python": py})
    cfg_save(cfg)
    step(5, total, "Mengisi .env satu per satu")
    guided_env(d)
    step(6, total, "Memasang perintah dan menyalakan bot")
    finish_setup(d)
    return 0


# ---- versi (backup/), rapikan, update OpsDeck sendiri
def do_snapshot(d: Path, version: str, note: str = "", force: bool = False) -> list[Check]:
    g = "Versi"
    if not re.fullmatch(r"[vV]?\d+(\.\d+){0,3}([-.][A-Za-z0-9]+)?", version.strip()):
        return [Check(g, "Nama versi", "fail", "format tidak valid. Contoh: 1.2 atau v1.2")]
    name = "v" + version.strip().lstrip("vV")
    dest = d / "backup" / name
    if dest.exists() and not force:
        return [Check(g, "Snapshot", "fail", f"{name} sudah ada. Pakai nama lain atau --force")]
    dest.mkdir(parents=True, exist_ok=True)
    for f in ("bot.py", "persona.example.txt", ".env.example", "requirements.txt"):
        if (d / f).exists():
            shutil.copy2(d / f, dest / f)
    src = bot_source(d)
    feats = ", ".join(label for fn, label in FEATURES if re.search(rf"def {fn}\b", src)) or "-"
    today = dt.date.today().isoformat()
    (dest / "CATATAN.md").write_text(f"# Versi {name}\n\n- Tanggal: {today}\n- Catatan: {note or '-'}\n- Fitur di bot.py: {feats}\n", encoding="utf-8")
    cl = d / "backup" / "CHANGELOG.md"
    entry = f"## {name} ({today})\n\n- {note or 'Snapshot versi.'}\n- Fitur: {feats}\n\n"
    text = cl.read_text(encoding="utf-8") if cl.exists() else "# Riwayat versi\n\nSetiap versi tersimpan di folder bernama sama dan bisa dicoba lewat 'opsdeck setup'.\n\n"
    k = text.find("\n## ")
    cl.write_text((text + entry) if k < 0 else text[:k + 1] + entry + text[k + 1:], encoding="utf-8")
    return [Check(g, "Snapshot", "ok", f"{dest.relative_to(d.parent) if d.parent in dest.parents else dest}"),
            Check(g, "Langkah berikut", "info", f"git add -A && opsdeck scan && git commit -m 'versi {name}' && git tag -a {name.lstrip('v')} -m '{note or name}' && git push origin main --tags")]


def is_bak(name: str) -> bool:
    return fnmatch.fnmatch(name, "*.bak") or fnmatch.fnmatch(name, "*.bak-*") or fnmatch.fnmatch(name, "*.bak.*")


def is_patch(name: str) -> bool:
    return name in ("terapkan.py", "patch_fix.py", "perpendek.py") or fnmatch.fnmatch(name, "tambah_*.py")


def plan_tidy(d: Path) -> tuple[Path, Path, list[tuple[Path, Path, str]]]:
    root, tgt = (d.parent, d) if d.name == BOT_SUBDIR else (d, d / BOT_SUBDIR)
    moves: list[tuple[Path, Path, str]] = []
    seen: set[Path] = set()

    def add(src: Path, dst: Path, why: str, dup_ok: bool = False) -> None:
        if not src.exists() or src in seen or src.resolve() == dst.resolve():
            return
        if dst.exists():   # tidak pernah menimpa; berkas contoh/skrip kembar diarsipkan
            alt = tgt / "backup" / "arsip-lokal" / src.name
            if not dup_ok or alt.exists():
                return
            dst, why = alt, why + " (sudah ada di AI-GF/, salinan lama diarsipkan)"
        seen.add(src)
        moves.append((src, dst, why))
    if tgt != d:   # masih tata letak datar: pindahkan berkas bot ke AI-GF/
        for n in (".env", ".env.example", "persona.txt", "persona.example.txt", "bot.py", "memori.db", "luna.log", "jalankan.sh", "requirements.txt", "venv"):
            add(root / n, tgt / n, "berkas bot", dup_ok=n in (".env.example", "persona.example.txt", "requirements.txt"))
        add(root / "backups", tgt / "cadangan", "cadangan database")
        add(root / "cadangan", tgt / "cadangan", "cadangan database")
        add(root / "install.sh", tgt / "tools" / "install.sh", "pemasang lama (diganti OpsDeck)", dup_ok=True)
    add(tgt / "backups", tgt / "cadangan", "cadangan database")
    for folder in {root, tgt}:
        if not folder.is_dir():
            continue
        for p in sorted(folder.iterdir()):
            if not p.is_file():
                continue
            if is_bak(p.name):
                add(p, tgt / "backup" / "arsip-lokal" / p.name, "salinan lama")
            elif p.name == "_.env.example":
                add(p, tgt / "backup" / "arsip-lokal" / p.name, "duplikat bernama aneh")
            elif is_patch(p.name):
                add(p, tgt / "tools" / p.name, "skrip tambahan", dup_ok=True)
            elif fnmatch.fnmatch(p.name, "opsdeck-report-*.md"):
                add(p, tgt / "laporan" / p.name, "laporan lokal")
    return root, tgt, moves


def apply_tidy(d: Path, assume_yes: bool = False) -> list[Check]:
    g = "Rapikan"
    root, tgt, moves = plan_tidy(d)
    if not moves:
        return [Check(g, "Folder", "ok", "sudah rapi, tidak ada yang perlu dipindah")]
    print(paint("1", f"\nRencana ({len(moves)} berkas/folder dipindah, tidak ada yang dihapus):"))
    for src, dst, why in moves:
        print(f"  {src.relative_to(root)}  →  {dst.relative_to(root)}   {paint('2', why)}")
    if not assume_yes and not confirm("\nLanjutkan memindahkan?", False):
        return [Check(g, "Dibatalkan", "info", "tidak ada yang diubah")]
    if (tmux_alive() or bot_processes()) and (assume_yes or confirm("Bot sedang berjalan. Hentikan dulu agar aman?", True)):
        bot_stop()
        time.sleep(1)
    for _, dst, _ in moves:
        dst.parent.mkdir(parents=True, exist_ok=True)
    for src, dst, _ in moves:
        shutil.move(str(src), str(dst))
    for sub in ("backup", "tools"):
        (tgt / sub).mkdir(parents=True, exist_ok=True)
    out = [Check(g, "Dipindah", "ok", f"{len(moves)} item; bot sekarang di {tgt}")]
    cfg = cfg_load()
    cfg["dir"] = str(tgt)
    cfg_save(cfg)
    for sc in (tgt / "jalankan.sh", Path.home() / ".termux" / "boot" / "luna.sh"):   # perbarui jalur lama
        if sc.exists():
            t = sc.read_text(encoding="utf-8")
            if str(root) in t and str(tgt) not in t:
                sc.write_text(t.replace(str(root), str(tgt)), encoding="utf-8")
                out.append(Check(g, "Jalur skrip", "ok", f"{sc.name} diperbarui ke folder baru"))
    gi = root / ".gitignore"
    if not gi.exists() or "arsip-lokal" not in gi.read_text(encoding="utf-8"):
        if gi.exists():
            shutil.copy2(gi, tgt / "backup" / "arsip-lokal" / ".gitignore.lama")
        gi.write_text(GITIGNORE_TEXT, encoding="utf-8")
        out.append(Check(g, ".gitignore", "ok", "diperbarui untuk tata letak baru (yang lama disimpan di backup/arsip-lokal/)"))
    out.append(Check(g, "Langkah berikut", "info", "opsdeck scan  →  git add -A  →  git commit  →  git push. Nyalakan bot lagi: opsdeck start"))
    return out


def self_update() -> list[Check]:
    d = find_repo() or Path(__file__).resolve().parent
    return check_update(d, pull=True)[0]


# ----------------------------------------------------------------- main
def main(argv=None) -> int:
    global COLOR
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--dir", default=argparse.SUPPRESS, help="folder bot (berisi bot.py); bawaan: LUNA_DIR, ~/.opsdeck.json, ~/luna, ~/ai, ./")
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="keluaran JSON")
    grp = common.add_mutually_exclusive_group()
    grp.add_argument("--color", action="store_true", default=argparse.SUPPRESS, help="paksa warna")
    grp.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS, help="matikan warna")
    ap = argparse.ArgumentParser(prog="opsdeck", description="OpsDeck: toolkit operasional untuk Termux / Linux. Tanpa argumen: menu interaktif.", parents=[common])
    sub = ap.add_subparsers(dest="cmd", metavar="perintah")
    for name, helptext in (("status", "kesehatan perangkat"), ("net", "latensi jaringan"), ("bot", "kesehatan bot Luna"), ("all", "status + net + bot"),
                           ("menu", "menu interaktif"), ("install", "pasang perintah 'opsdeck'")):
        sub.add_parser(name, help=helptext, parents=[common])
    b = sub.add_parser("backup", help="cadangkan memori.db", parents=[common])
    b.add_argument("--keep", type=int, default=14, help="jumlah cadangan yang disimpan (bawaan 14)")
    u = sub.add_parser("update", help="cek / tarik pembaruan dari GitHub", parents=[common])
    u.add_argument("--pull", action="store_true", help="langsung tarik (git pull --ff-only)")
    sc = sub.add_parser("scan", help="pindai rahasia & berkas pribadi sebelum upload", parents=[common])
    sc.add_argument("--staged", action="store_true", help="hanya berkas yang di-stage (untuk hook)")
    sc.add_argument("--hook", action="store_true", help="pasang pre-commit hook")
    s = sub.add_parser("stb", help="cek STB lewat SSH", parents=[common])
    s.add_argument("host")
    s.add_argument("--user", default="root")
    s.add_argument("--port", type=int, default=22)
    s.add_argument("--service", default="pacarai")
    r = sub.add_parser("report", help="laporan Markdown", parents=[common])
    r.add_argument("--out", help="berkas keluaran (bawaan: opsdeck-report-TANGGAL.md)")
    r.add_argument("--stb", help="sertakan cek STB untuk host ini")
    w = sub.add_parser("watch", help="dasbor langsung", parents=[common])
    w.add_argument("--interval", type=float, default=5.0)
    w.add_argument("--net", action="store_true", help="sertakan cek jaringan (lebih lambat)")
    for i in range(1, 22):
        sub.add_parser(str(i), help=argparse.SUPPRESS, parents=[common])   # jalan pintas nomor menu
    st = sub.add_parser("setup", help="pemasang: lokasi, paket, clone, .env berpemandu, nyalakan bot", parents=[common])
    st.add_argument("--repo", help="URL repo GitHub (bawaan: repo Pacar-AI)")
    st.add_argument("--skip-install", action="store_true", help="lewati pemasangan paket sistem dan pip")
    rp = sub.add_parser("rapikan", help="rapikan folder ke tata letak AI-GF/ (tidak menghapus apa pun)", parents=[common])
    rp.add_argument("--yes", action="store_true", help="langsung jalankan tanpa konfirmasi")
    sn = sub.add_parser("snapshot", help="simpan versi bot saat ini ke AI-GF/backup/VERSI", parents=[common])
    sn.add_argument("version")
    sn.add_argument("--note", default="")
    sn.add_argument("--force", action="store_true")
    for nm, hp in (("self-update", "perbarui opsdeck.py (tools)"), ("start", "nyalakan bot (tmux)"), ("stop", "hentikan bot"), ("restart", "restart bot"), ("boot", "pasang skrip auto-start Termux:Boot"), ("restore", "kembalikan berkas terhapus"), ("publish", "commit, push, tag, release")):
        sub.add_parser(nm, help=hp, parents=[common])
    args = ap.parse_args(argv)
    for k, v in (("dir", None), ("json", False), ("color", False), ("no_color", False)):   # opsi umum boleh di depan atau di belakang perintah
        if not hasattr(args, k):
            setattr(args, k, v)
    COLOR = args.color or (sys.stdout.isatty() and not args.no_color and "NO_COLOR" not in os.environ and not args.json)
    cmd = args.cmd or ("menu" if sys.stdin.isatty() and sys.stdout.isatty() else "all")
    if cmd.isdigit():
        try:
            return run_number(int(cmd), args)
        except (Keluar, KeyboardInterrupt):
            print()
            return 0

    if cmd == "menu":
        try:
            return menu_main(args)
        except (Keluar, KeyboardInterrupt):
            print("\nSampai jumpa.")
            return 0
    if cmd in ("restore", "publish"):
        top = find_repo(args.dir)
        if not top:
            return emit(args, [Check("Repo", "Folder", "fail", "repo tidak ditemukan (pakai --dir)")], cmd)
        try:
            return emit(args, restore_deleted(top) if cmd == "restore" else publish(top), cmd)
        except (Keluar, KeyboardInterrupt):
            print("\nDibatalkan.")
            return 0
    if cmd in ("status", "net", "bot"):
        return emit(args, collect(args, [cmd]), cmd)
    if cmd == "all":
        return emit(args, collect(args, ["status", "net", "bot"]), "ringkasan")
    if cmd == "install":
        return emit(args, install_launcher(args.dir), "instalasi")
    if cmd == "backup":
        return emit(args, do_backup(find_bot_dir(args.dir), args.keep), "cadangan")
    if cmd == "update":
        d = find_bot_dir(args.dir) or find_repo(args.dir)
        if not d:
            return emit(args, [Check("Update", "Folder", "fail", "bot.py tidak ditemukan (pakai --dir)")], "update")
        return emit(args, check_update(d, pull=args.pull)[0], "update")
    if cmd == "scan":
        bd = find_bot_dir(None)
        root = Path(args.dir).expanduser().resolve() if args.dir else ((repo_root(bd) or bd) if bd else Path.cwd())
        checks = scan_files(root, staged=args.staged)
        if args.hook:
            checks.append(install_hook(root))
        return emit(args, checks, f"pindai rilis: {root}")
    if cmd == "setup":
        try:
            return run_setup(args)
        except (Keluar, KeyboardInterrupt):
            print("\nDibatalkan. Progres yang sudah tersimpan tidak hilang; jalankan 'opsdeck setup' untuk melanjutkan.")
            return 0
    if cmd == "self-update":
        return emit(args, self_update(), "update opsdeck")
    if cmd == "rapikan":
        d = find_bot_dir(args.dir)
        if not d:
            return emit(args, [Check("Rapikan", "Folder", "fail", "bot.py tidak ditemukan (pakai --dir)")], "rapikan")
        try:
            return emit(args, apply_tidy(d, args.yes), "rapikan")
        except (Keluar, KeyboardInterrupt):
            print("\nDibatalkan.")
            return 0
    if cmd == "snapshot":
        d = find_bot_dir(args.dir)
        return emit(args, do_snapshot(d, args.version, args.note, args.force) if d else [Check("Versi", "Folder", "fail", "bot.py tidak ditemukan")], "versi")
    if cmd in ("start", "stop", "restart"):
        d = find_bot_dir(args.dir)
        if cmd != "stop" and not d:
            print("bot.py tidak ditemukan (pakai --dir)")
            return 1
        if cmd in ("stop", "restart"):
            print(bot_stop())
            time.sleep(1 if cmd == "restart" else 0)
        if cmd in ("start", "restart"):
            msg = bot_start(d)
            print(msg)
            return 0 if ("dimulai" in msg or "sudah berjalan" in msg) else 1
        return 0
    if cmd == "boot":
        print(install_boot())
        return 0
    if cmd == "stb":
        return emit(args, check_stb(args.host, args.user, args.port, args.service), "STB")
    if cmd == "report":
        checks = collect(args, ["status", "net", "bot"])
        if args.stb:
            checks += check_stb(args.stb, "root", 22, "pacarai")
        path = Path(args.out or f"opsdeck-report-{dt.datetime.now():%Y%m%d-%H%M}.md")
        path.write_text(to_markdown(checks), encoding="utf-8")
        code = emit(args, checks, "laporan") if not args.json else summarize(checks)[1]
        if not args.json:
            print(f"Laporan Markdown disimpan: {path.resolve()}")
        return code
    if cmd == "watch":
        parts = ["status", "bot"] + (["net"] if args.net else [])
        try:
            while True:
                checks = collect(args, parts)
                if sys.stdout.isatty():
                    print("\033[2J\033[H", end="")
                header(f"watch tiap {args.interval:g} dtk (Ctrl+C keluar)")
                render(checks)
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\nberhenti.")
            return 0
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:   # mis. keluaran dialirkan ke head
        sys.stderr.close()
        sys.exit(0)
