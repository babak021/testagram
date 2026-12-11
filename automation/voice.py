"""Voice notes: validate <=60s and make the two formats the platforms accept
(IG DM: AAC/M4A; Telegram + WhatsApp voice: OGG/Opus)."""
import json
import os
import subprocess

MAX_S = 120.5


def duration(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
                           capture_output=True, text=True, timeout=30, check=False)
        return float(json.loads(r.stdout)["format"]["duration"])
    except Exception:
        return None


def convert(src, stem):
    """stem = path without extension; writes stem.m4a and stem.ogg. Returns whole seconds."""
    for ext, args in ((".m4a", ["-c:a", "aac", "-b:a", "64k"]), (".ogg", ["-c:a", "libopus", "-b:a", "32k", "-ar", "48000", "-ac", "1"])):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-vn", *args, stem + ext],
                       check=True, timeout=120)
    return int(round(duration(stem + ".m4a") or 0))


def remove(stem):
    for ext in (".m4a", ".ogg"):
        try:
            os.remove(stem + ext)
        except OSError:
            pass
