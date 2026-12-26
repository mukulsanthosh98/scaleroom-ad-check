#!/usr/bin/env python3
"""Gets an ad ready for a compliance check: what is seen, what is said, what is heard.

  adcheck.py look FILE [--out DIR]     read a video, audio file or picture
  adcheck.py frame FILE --at 3.2,7     save full-size frames at these seconds
  adcheck.py setup                     install everything now instead of on first use
  adcheck.py rules                     print the path of the newest rules file
  adcheck.py status                    show what is installed

It needs Python 3.9 or newer. Everything else (ffmpeg, faster-whisper, the speech
model) is installed on first use into a private folder, not into your system. If
ffmpeg, faster-whisper or its model is already on the machine, that copy is used.
Your ad stays on the machine that runs this script. Nothing is uploaded by it.
"""
import argparse
import csv
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
CONFIG = json.loads((SKILL / "skill.json").read_text(encoding="utf-8"))
HOME = Path(os.environ.get("ADCHECK_HOME") or Path.home() / ".cache" / "scaleroom-ad-check")
PYDIR = HOME / f"python-{sys.version_info[0]}.{sys.version_info[1]}"

# Exact versions this was tested with, then a looser set for machines they don't fit.
PACKAGES = {
    "picture": (["numpy", "pillow", "imageio-ffmpeg==0.8.2"], ["numpy", "pillow", "imageio-ffmpeg"]),
    "speech": (["faster-whisper==1.2.1"], ["faster-whisper>=1.0,<2"]),
    "sounds": (["sherpa-onnx==2.0.4"], ["sherpa-onnx"]),
}
IMPORTS = {"picture": "numpy, PIL, imageio_ffmpeg", "speech": "faster_whisper", "sounds": "sherpa_onnx"}

# Whisper "base", many languages, MIT licence. Fixed revision, checked after download.
MODEL_URL = "https://huggingface.co/Systran/faster-whisper-base/resolve/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66/"
MODEL_FILES = {
    "config.json": "56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a",
    "tokenizer.json": "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    "vocabulary.txt": "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    "model.bin": "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9",
}
IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
# Sounds worth telling the reviewer about. Speech is covered by the transcript.
SOUNDS = {
    "Music": ("Music", "Singing", "Song", "Jingle (music)", "Background music", "Theme music", "Rapping"),
    "Siren or alarm": ("Siren", "Alarm", "Civil defense siren", "Police car (siren)", "Smoke detector, smoke alarm",
                       "Ambulance (siren)", "Fire engine, fire truck (siren)", "Buzzer", "Emergency vehicle"),
    "Gunshot or explosion": ("Gunshot, gunfire", "Machine gun", "Explosion", "Fusillade", "Artillery fire"),
    "Screaming or crying": ("Screaming", "Crying, sobbing", "Wail, moan"),
    "Phone or notification sound": ("Telephone bell ringing", "Ringtone", "Telephone", "Alarm clock"),
}


class Problem(Exception):
    pass


def say(text):
    print(text, file=sys.stderr, flush=True)


def run(cmd, timeout=600, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, timeout=timeout, **kw)


# ---------- setup ----------

def python_in_env():
    return PYDIR / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def has(part):
    if not python_in_env().exists():
        return False
    return run([python_in_env(), "-c", "import " + IMPORTS[part]], timeout=120).returncode == 0


def make_env():
    if python_in_env().exists() and run([python_in_env(), "-m", "pip", "--version"], 60).returncode == 0:
        return
    if sys.version_info < (3, 9):
        raise Problem("Python 3.9 or newer is needed, this is " + sys.version.split()[0])
    HOME.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(PYDIR, ignore_errors=True)
    r = run([sys.executable, "-m", "venv", PYDIR])
    if r.returncode:
        # Some Linux installs ship Python without venv. virtualenv does the same job.
        shutil.rmtree(PYDIR, ignore_errors=True)
        tool = HOME / "virtualenv"
        run([sys.executable, "-m", "pip", "install", "-q", "--target", tool, "virtualenv"])
        r = run([sys.executable, "-m", "virtualenv", "-q", PYDIR], env={**os.environ, "PYTHONPATH": str(tool)})
        if r.returncode:
            raise Problem("could not create a private Python folder: " + tail(r))


def tail(r):
    lines = (r.stderr or r.stdout or b"").decode("utf-8", "replace").strip().splitlines()
    return lines[-1][:300] if lines else "no message"


def whisper_python():
    """A Python on this machine that already has faster-whisper, so it isn't downloaded twice."""
    note = HOME / "whisper-python.txt"
    known = note.read_text(encoding="utf-8").strip() if note.exists() else ""
    exe = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    places = [known, str(python_in_env())]
    places += [shutil.which(n) for n in ("python3", "python", "python3.14", "python3.13", "python3.12", "python3.11",
                                         "python3.10", "python3.9")]
    places += [sys._base_executable if hasattr(sys, "_base_executable") else sys.executable]
    places += [str(p) for root in (data / "uv/tools", data / "pipx/venvs", Path.home() / ".local/pipx/venvs")
               for p in sorted(root.glob("*/" + exe))]
    for p in dict.fromkeys(places):
        if not p or not Path(p).exists():
            continue
        try:
            ok = run([p, "-c", "import faster_whisper, numpy"], 60, cwd=tempfile.gettempdir(), env=clean_env()).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        if ok:
            if writable():
                note.write_text(p, encoding="utf-8")
            return p
    return None


def writable():
    """False in apps that only let commands write inside the project, once setup is done."""
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=HOME):
            return True
    except OSError:
        return False


def clean_env():
    env = {**os.environ, "PYTHONUTF8": "1", "ADCHECK_HOME": str(HOME)}
    env.pop("PYTHONPATH", None)
    return env


def install(part):
    if part == "speech" and whisper_python():
        return
    if has(part):
        return
    if not writable():
        raise Problem(f"setup needs to write to {HOME} and use the internet, and this app blocked it. "
                      "Ask for permission to run the same command outside the sandbox")
    make_env()
    say(f"First run: installing the {part} tools ...")
    for wanted in PACKAGES[part]:
        r = run([python_in_env(), "-m", "pip", "install", "-q", "--disable-pip-version-check",
                 "--only-binary", ":all:", *wanted], timeout=1200)
        if r.returncode == 0 and has(part):
            return
    raise Problem(f"could not install the {part} tools: {tail(r)}")


def ffmpeg():
    """The ffmpeg already on this machine if there is one, otherwise the private copy."""
    for found in (shutil.which("ffmpeg"), "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if found and Path(found).exists() and run([found, "-version"], 30).returncode == 0:
            return found
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Redirects(urllib.request.HTTPRedirectHandler):
    """Remembers where a download was sent, so a blocked server can be named."""
    host = ""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        Redirects.host = urllib.parse.urlsplit(newurl).netloc
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, dest, digest, deadline):
    """Download with resume. A half-finished file is kept for the next try."""
    part = dest.with_suffix(dest.suffix + ".part")
    last = None
    for attempt in range(4):
        have = part.stat().st_size if part.exists() else 0
        req = urllib.request.Request(url, headers={"User-Agent": "scaleroom-ad-check"})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            Redirects.host = urllib.parse.urlsplit(url).netloc
            with urllib.request.build_opener(Redirects).open(req, timeout=20) as r, \
                    open(part, "ab" if r.status == 206 else "wb") as f:
                while True:
                    block = r.read(1 << 18)
                    if not block:
                        break
                    f.write(block)
                    if time.time() > deadline:
                        raise Problem("the download is too slow, run the same command again to carry on")
            if sha256(part) == digest:
                part.replace(dest)
                return
            part.unlink()
            last = "the file arrived damaged"
        except urllib.error.HTTPError as e:
            last = f"{Redirects.host} answered {e.code}"
            if e.code == 416:
                part.unlink(missing_ok=True)
            elif e.code != 429 and e.code < 500:
                break
        except OSError as e:
            last = f"{Redirects.host} is blocked or not reachable, {getattr(e, 'reason', e)}"
            if "403" in last or "Name or service" in last or "nodename" in last:
                break
        time.sleep(3 * (attempt + 1))
    raise Problem(last)


def git(*args, cwd=None, timeout=300):
    if not shutil.which("git"):
        raise Problem("git is not installed")
    r = run(["git", "-c", "advice.detachedHead=false", *args], timeout, cwd=cwd,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"})
    if r.returncode:
        raise Problem("git: " + tail(r))
    return r.stdout


def repo_url():
    repo = os.environ.get("ADCHECK_REPO") or CONFIG["repo"]
    if not repo:
        return None
    return repo if "://" in repo else f"https://github.com/{repo}"


def model_ready(folder):
    return all((folder / n).exists() for n in MODEL_FILES)


def speech_model():
    """Returns the model folder, downloading it the first time."""
    folder = HOME / "speech-model"
    if model_ready(folder):
        return folder
    hub = Path(os.environ.get("HF_HOME") or Path.home() / ".cache/huggingface") / "hub"
    for size in ("base", "small"):  # one that faster-whisper downloaded earlier
        for snap in hub.glob(f"models--Systran--faster-whisper-{size}/snapshots/*"):
            if model_ready(snap):
                return snap
    if not writable():
        raise Problem("the speech model is not downloaded yet and this app blocked it. "
                      "Ask for permission to run the same command outside the sandbox")
    folder.mkdir(parents=True, exist_ok=True)
    say("First run: downloading the speech model (about 150 MB) ...")
    problems = []
    try:
        deadline = time.time() + 420
        for name, digest in MODEL_FILES.items():
            if not (folder / name).exists():
                fetch(MODEL_URL + name, folder / name, digest, deadline)
        return folder
    except Problem as e:
        problems.append(str(e))
    if repo_url():
        say("That source did not work, trying the copy on GitHub ...")
        tmp = HOME / "speech-model-git"
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            git("clone", "-q", "--depth", "1", "--branch", CONFIG["speech_branch"], repo_url(), tmp, timeout=600)
            for name, digest in MODEL_FILES.items():
                pieces = sorted(tmp.glob(name + ".part-*")) or [tmp / name]
                joined = folder / (name + ".join")
                with open(joined, "wb") as out:
                    for p in pieces:
                        with open(p, "rb") as f:
                            shutil.copyfileobj(f, out)
                if sha256(joined) != digest:
                    raise Problem(f"{name} is damaged")
                joined.replace(folder / name)
            return folder
        except (Problem, OSError, subprocess.TimeoutExpired) as e:
            problems.append(f"github.com: {e}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    raise Problem("the speech model could not be downloaded (" + "; ".join(problems) + ")")


def in_env(argv):
    """Run this same script again with the private Python."""
    if Path(sys.prefix).resolve() == PYDIR.resolve():
        return
    sys.exit(subprocess.run([str(python_in_env()), "-I", str(Path(__file__).resolve()), *argv],
                            env=clean_env()).returncode)


# ---------- rules ----------

def verified(text):
    m = re.search(r"^Last verified: (\d{4}-\d{2}-\d{2})$", text, re.M)
    return datetime.date.fromisoformat(m.group(1)) if m else None


def newest_rules():
    """The bundled rules, or newer ones from the public repository. Text only, never code."""
    bundled = SKILL / "references" / "rules.md"
    cached = HOME / "rules.md"
    best, source, note = bundled, "bundled copy", "no online copy is set up"
    url = repo_url()
    new = None
    if url:
        try:
            if "github.com/" in url:
                raw = url.replace("github.com/", "raw.githubusercontent.com/", 1)
                with urllib.request.urlopen(f"{raw}/{CONFIG['branch']}/{CONFIG['rules_path']}", timeout=15) as r:
                    new = r.read(300_000).decode("utf-8")
        except (OSError, ValueError):
            pass
        if new is None:
            tmp = Path(tempfile.mkdtemp()) / "rules"
            try:
                git("clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout",
                    "--branch", CONFIG["branch"], url, tmp, timeout=90)
                new = git("show", "HEAD:" + CONFIG["rules_path"], cwd=tmp, timeout=60).decode("utf-8")
            except (Problem, OSError, ValueError, subprocess.TimeoutExpired):
                pass
            shutil.rmtree(tmp.parent, ignore_errors=True)
        note = "checked online just now" if new else "the online copy could not be reached"
        if new and new.startswith("# Ad rules by platform") and verified(new):
            if not writable():
                cached = Path(tempfile.gettempdir()) / "scaleroom-ad-check-rules.md"
            cached.write_text(new, encoding="utf-8")
    if cached.exists():
        text = cached.read_text(encoding="utf-8")
        if verified(text) and verified(text) > verified(bundled.read_text(encoding="utf-8")):
            best, source = cached, "newer online copy"
    date = verified(best.read_text(encoding="utf-8"))
    age = (datetime.date.today() - date).days
    return {"file": str(best), "source": source, "online": note, "last_verified": str(date), "days_old": age,
            "re_read_live_pages": age >= 30}


# ---------- picture ----------

def probe(ff, path):
    text = run([ff, "-hide_banner", "-i", path], 60).stderr.decode("utf-8", "replace")
    info = {"video": False, "audio": False, "seconds": 0.0}
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    if d:
        info["seconds"] = int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3])
    for line in text.splitlines():
        if re.search(r"Stream #.*Video:", line) and "attached pic" not in line:
            size = re.search(r"\b(\d{2,5})x(\d{2,5})\b", line)
            fps = re.search(r"([\d.]+) fps", line)
            info.update(video=True, width=int(size[1]), height=int(size[2]), fps=float(fps[1]) if fps else 25.0)
        elif re.search(r"Stream #.*Audio:", line):
            info["audio"] = True
        elif "rotation of" in line and re.search(r"-?90\.|-?270\.", line) and info["video"]:
            info["width"], info["height"] = info["height"], info["width"]
    if not (info["video"] or info["audio"]):
        raise Problem("this does not look like a video, audio file or picture")
    return info


def clock(t):
    return f"{int(t // 60)}:{t % 60:04.1f}"


def small_frames(ff, path, info, rate):
    """The whole video as tiny grey frames, for finding changes and flashing."""
    import numpy as np
    w, h = 36, 64
    r = run([ff, "-v", "error", "-i", path, "-an", "-vf", f"fps={rate},scale={w}:{h}:flags=area,format=gray",
             "-f", "rawvideo", "-"], 1800)
    a = np.frombuffer(r.stdout, np.uint8)
    return a[:len(a) // (w * h) * w * h].reshape(-1, h, w)


def pick_moments(small, rate, limit):
    """One moment per change on screen, and never more than two seconds without one."""
    import numpy as np
    # Text appearing changes a small area a lot, so compare in blocks and take the worst.
    blocks = small.reshape(len(small), 8, 8, 9, 4).mean((2, 4))
    level = 18
    gap_max = max(2.0, len(small) / rate / limit * 1.5)
    while True:
        keep = [0]
        for i in range(1, len(small)):
            gap = (i - keep[-1]) / rate
            changed = np.abs(blocks[i] - blocks[keep[-1]]).max() > level
            if (changed and gap >= 0.5) or gap >= gap_max:
                keep.append(i)
        if len(small) - 1 - keep[-1] > rate * 0.4:
            keep.append(len(small) - 1)
        if len(keep) <= limit or level > 200:
            return [round(i / rate, 2) for i in keep][:limit + 1]
        level *= 1.25
        gap_max *= 1.05


def flashing(small, rate):
    """Seconds where the whole picture swings between light and dark three or more times."""
    import numpy as np
    mean = small.mean((1, 2)) / 255
    swings, last, way = [], mean[0], 0
    for i, v in enumerate(mean):
        if way >= 0 and v < last - 0.1 or way <= 0 and v > last + 0.1:
            way = 1 if v > last else -1
            swings.append(i / rate)
            last = v
        elif (v - last) * way > 0 or way == 0:
            last = v
    hits = [a for a, b in zip(swings, swings[5:]) if b - a <= 1.0]
    out = []
    for t in hits:
        if not out or t - out[-1] > 2:
            out.append(t)
    return [clock(t) for t in out]


def grab(ff, path, t, dest, vf=None):
    cmd = [ff, "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1"]
    if vf:
        cmd += ["-vf", vf]
    run([*cmd, "-q:v", "2", dest], 120)
    return Path(dest).exists()


def contact_sheets(ff, path, info, moments, out):
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image, ImageDraw, ImageFont
    ratio = info["width"] / info["height"]
    cols, rows = (4, 2) if ratio < 0.7 else (3, 2) if ratio < 1.2 else (2, 3)
    w = (1560 - 8 * (cols - 1)) // cols
    h = round(w / ratio)
    tmp = out / "tmp"
    tmp.mkdir(exist_ok=True)
    files = [tmp / f"{i}.jpg" for i in range(len(moments))]
    # The last moment can fall just past the final frame, so step back a little if needed.
    def one(job):
        t, f = job
        return any(grab(ff, path, max(0, t - back), f, f"scale={w}:{h}") for back in (0, 0.15, 0.5))
    with ThreadPoolExecutor(4) as pool:
        ok = list(pool.map(one, zip(moments, files)))
    shots = [(t, f) for t, f, good in zip(moments, files, ok) if good]
    try:
        font = ImageFont.load_default(20)
    except TypeError:
        font = ImageFont.load_default()
    sheets = []
    for n in range(0, len(shots), cols * rows):
        group = shots[n:n + cols * rows]
        used = -(-len(group) // cols)
        sheet = Image.new("RGB", (cols * w + 8 * (cols - 1), used * (h + 36)), "white")
        draw = ImageDraw.Draw(sheet)
        for k, (t, f) in enumerate(group):
            x, y = k % cols * (w + 8), k // cols * (h + 36)
            draw.text((x + 4, y + 4), clock(t), fill="black", font=font)
            with Image.open(f) as im:
                sheet.paste(im, (x, y + 30))
        name = out / f"sheet_{n // (cols * rows) + 1:02d}.jpg"
        sheet.save(name, quality=90)
        sheets.append(str(name))
    shutil.rmtree(tmp, ignore_errors=True)
    return sheets, len(shots)


def look_picture(path, out):
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 300_000_000
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            back = Image.new("RGBA", im.size, "white")
            im = Image.alpha_composite(back, im)
        im = im.convert("RGB")
        w, h = im.size
        whole = im.copy()
        whole.thumbnail((1560, 1560))
        files = [out / "whole.jpg"]
        whole.save(files[0], quality=92)
        if max(w, h) > 2000:  # close-ups, so small print can be read
            for i, (l, t) in enumerate([(0, 0), (.45, 0), (0, .3), (.45, .3), (0, .6), (.45, .6)], 1):
                part = im.crop((int(l * w), int(t * h), int((l + .55) * w), int((t + .4) * h)))
                part.thumbnail((1560, 1560))
                files.append(out / f"close_{i}.jpg")
                part.save(files[-1], quality=92)
    return {"kind": "picture", "size": f"{w}x{h}", "picture": {"status": "ready", "files": [str(f) for f in files]},
            "words": {"status": "not needed"}, "sounds": {"status": "not needed"}}


# ---------- sound ----------

def load_sound(ff, path, out):
    import numpy as np
    wav = out / "sound.wav"
    r = run([ff, "-v", "error", "-y", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav], 1800)
    if r.returncode or not wav.exists():
        raise Problem("the sound could not be opened: " + tail(r))
    with wave.open(str(wav)) as f:
        data = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32) / 32768
    wav.unlink()
    return data


def words(audio, language, out):
    """Runs in whichever Python has faster-whisper, which may not be this one."""
    import numpy as np
    py = whisper_python()
    if not py:
        raise Problem("faster-whisper could not be installed. Check the internet connection and run it again")
    model = speech_model()
    sound, answer = out / "sound.npy", out / "words.json"
    np.save(sound, audio)
    r = run([py, Path(__file__).resolve(), "_words", sound, "--out", answer, "--model", model,
             *(["--language", language] if language else [])], 3600, env=clean_env())
    sound.unlink()
    if r.returncode or not answer.exists():
        raise Problem("faster-whisper stopped: " + tail(r))
    result = json.loads(answer.read_text(encoding="utf-8"))
    answer.unlink()
    return result


def transcribe(sound, model_folder, language):
    import numpy as np
    from faster_whisper import WhisperModel
    audio = np.load(sound)
    model = WhisperModel(str(model_folder), device="cpu", compute_type="int8")
    found, info = model.transcribe(audio, language=language, beam_size=5, condition_on_previous_text=False)
    lines = []
    for s in found:
        text = s.text.strip()
        if not any(c.isalnum() for c in text):
            continue
        unsure = s.no_speech_prob > 0.6 or s.avg_logprob < -1.0 or s.compression_ratio > 2.4 \
            or info.language_probability < 0.5
        lines.append({"from": clock(s.start), "to": clock(s.end), "text": text, "unsure": unsure})
    return {"status": "heard" if lines else "no speech found", "language": info.language,
            "language_sure": round(info.language_probability, 2), "lines": lines}


def sounds(audio):
    import numpy as np
    import sherpa_onnx as so
    labels = SKILL / "assets" / "sounds.csv"
    with open(labels, encoding="utf-8") as f:
        total = sum(1 for _ in csv.reader(f)) - 1
    tagger = so.AudioTagging(so.AudioTaggingConfig(
        model=so.AudioTaggingModelConfig(ced=str(SKILL / "assets" / "sounds.onnx"), num_threads=2),
        labels=str(labels), top_k=total))
    group = {name: g for g, names in SOUNDS.items() for name in names}
    hits, step = {}, 16000 * 5
    for start in range(0, len(audio), step):
        piece = audio[start:start + step]
        if len(piece) < 8000 or np.abs(piece).max() < 0.005:
            continue
        stream = tagger.create_stream()
        stream.accept_waveform(16000, piece)
        for e in tagger.compute(stream):
            g = group.get(e.name)
            # Music under a voice scores low, so it gets a lower bar than the rest.
            if g and e.prob > (0.05 if g == "Music" else 0.25):
                times = hits.setdefault(g, [])
                if clock(start / 16000) not in times:
                    times.append(clock(start / 16000))
    return hits


def look_media(path, out, language):
    ff = ffmpeg()
    info = probe(ff, path)
    result = {"kind": "video" if info["video"] else "audio", "length": clock(info["seconds"])}
    if info["video"]:
        result["size"] = f"{info['width']}x{info['height']}"
        rate = min(30, max(4, info["fps"])) if info["seconds"] <= 180 else 4
        small = small_frames(ff, path, info, rate)
        if not len(small):
            result["picture"] = {"status": "NOT CHECKED", "why": "no frames could be read"}
        else:
            every = max(1, round(rate / 4))
            moments = pick_moments(small[::every], rate / every, 64)
            sheets, count = contact_sheets(ff, path, info, moments, out)
            result["picture"] = {"status": "ready", "moments": count, "files": sheets}
            result["picture"]["possible_flashing"] = flashing(small, rate) if rate >= 12 else "not measured"
            if info["seconds"] > 128:
                result["picture"]["note"] = "Long video: moments are further apart. Use frame --at for anything in between."
    else:
        result["picture"] = {"status": "no picture"}
    if not info["audio"]:
        result["words"] = result["sounds"] = {"status": "no sound track"}
        return result
    try:
        import numpy as np
        audio = load_sound(ff, path, out)
        if not len(audio) or np.abs(audio).max() < 0.002:
            result["words"] = result["sounds"] = {"status": "silent sound track"}
            return result
    except Problem as e:
        result["words"] = result["sounds"] = {"status": "NOT CHECKED", "why": str(e)}
        return result
    # Save what is ready before the slow part, in case the run is cut off.
    result["words"] = result["sounds"] = {"status": "NOT CHECKED", "why": "still working when the run stopped, run it again"}
    write(out, result)
    try:
        result["words"] = words(audio, language, out)
    except Exception as e:
        result["words"] = {"status": "NOT CHECKED", "why": str(e)[:600]}
    try:
        result["sounds"] = {"status": "checked", "heard": sounds(audio)}
    except Exception as e:
        result["sounds"] = {"status": "NOT CHECKED", "why": str(e)[:300]}
    return result


def write(out, result):
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------- commands ----------

def report(result, out):
    print(f"KIND: {result['kind']}  LENGTH: {result.get('length', '-')}  SIZE: {result.get('size', '-')}")
    p = result["picture"]
    print(f"\nPICTURE: {p['status']}" + (f" ({p['why']})" if "why" in p else ""))
    for f in p.get("files", []):
        print("  open and read:", f)
    if "possible_flashing" in p:
        print("  possible flashing:", p["possible_flashing"] or "none found")
    if p.get("note"):
        print(" ", p["note"])
    w = result["words"]
    print(f"\nWORDS SPOKEN: {w['status']}" + (f" ({w['why']})" if "why" in w else ""))
    if w.get("lines"):
        print(f"  language: {w['language']} (sure: {w['language_sure']})")
        print("  (lines are split by pauses, not by sentence)")
        for l in w["lines"]:
            print(f"  [{l['from']} to {l['to']}] {l['text']}" + ("  (UNSURE)" if l["unsure"] else ""))
    s = result["sounds"]
    print(f"\nOTHER SOUNDS: {s['status']}" + (f" ({s['why']})" if "why" in s else ""))
    for name, times in s.get("heard", {}).items():
        print(f"  {name}: in the 5 seconds from {', '.join(times[:12])}")
    print("\nsaved in:", out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["look", "frame", "setup", "rules", "status", "_words"], metavar="command")
    ap.add_argument("file", nargs="?")
    ap.add_argument("--out", help="folder for the results")
    ap.add_argument("--at", help="seconds, for example 3.2,7")
    ap.add_argument("--language", help="two-letter code if the language is guessed wrong, for example es")
    ap.add_argument("--model", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.command == "_words":
        Path(a.out).write_text(json.dumps(transcribe(a.file, a.model, a.language)), encoding="utf-8")
        return

    if a.command == "rules":
        print(json.dumps(newest_rules(), indent=1))
        return
    if a.command == "status":
        print(json.dumps({"folder": str(HOME), **{p: has(p) for p in ("picture", "sounds")},
                          "faster_whisper": whisper_python() if HOME.exists() else None,
                          "speech_model": model_ready(HOME / "speech-model"),
                          "ffmpeg": shutil.which("ffmpeg") or "own copy"}, indent=1))
        return

    problems = []
    if a.command == "setup":
        for part in PACKAGES:
            try:
                install(part)
            except Problem as e:
                problems.append(str(e))
        try:
            speech_model()
        except Problem as e:
            problems.append(str(e))
        print("Ready." if not problems else "NOT READY:\n- " + "\n- ".join(problems))
        sys.exit(1 if problems else 0)

    if not a.file or not Path(a.file).is_file():
        raise Problem(f"file not found: {a.file}")
    path = Path(a.file).resolve()
    inside = Path(sys.prefix).resolve() == PYDIR.resolve()
    if not inside:
        install("picture")
        if a.command == "look" and path.suffix.lower() not in IMAGES:
            for part in ("speech", "sounds"):
                try:
                    install(part)
                except Problem as e:
                    say(str(e))  # the picture is still worth checking
        in_env(sys.argv[1:])

    out = Path(a.out).resolve() if a.out else (HOME if writable() else Path(tempfile.gettempdir()) / "adcheck") \
        / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    out.mkdir(parents=True, exist_ok=True)
    if a.command == "frame":
        ff = ffmpeg()
        for t in (a.at or "0").split(","):
            f = out / f"frame_{float(t):.2f}s.png"
            print(f if grab(ff, path, float(t), f) else f"no frame at {t}")
        return
    result = look_picture(path, out) if path.suffix.lower() in IMAGES else look_media(path, out, a.language)
    write(out, result)
    report(result, out)


if __name__ == "__main__":
    try:
        main()
    except (Problem, subprocess.TimeoutExpired) as e:
        print("PROBLEM:", e)
        sys.exit(1)
