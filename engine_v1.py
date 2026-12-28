#!/usr/bin/env python3
"""RatnaCrest AI — auto-clipping engine MVP.

One long Hindi/Hinglish video in -> 3-5 ready-to-post vertical Shorts out.

Pipeline: ingest (file or YouTube URL) -> transcribe (faster-whisper, Hindi,
word timestamps) -> moment selection (hook scoring over transcript windows)
-> vertical reframe -> Roman Hinglish karaoke captions (house style) -> render.

Usage:
  ~/workspace/.fwvenv/bin/python3 engine.py <video-file-or-youtube-url>
      [--clips 4] [--scan-minutes 50] [--start-minute 0]
      [--layout split|centre|blur] [--model small] [--out output/]

Needs the .fwvenv python (faster-whisper + yt-dlp live there).
"""
import argparse, json, os, re, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLKIT = HERE.parent / "clipping-agency" / "toolkit"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(TOOLKIT))
from romanize import romanize_text, romanize_word, clean_word  # noqa: E402
import captions as house_captions  # noqa: E402  (RatnaCrest caption renderer)

FONTS = TOOLKIT / "fonts"

# ---------------------------------------------------------------- ingest
def ingest(src: str, work: Path) -> Path:
    if src.startswith("http://") or src.startswith("https://"):
        out = work / "source.mp4"
        if not out.exists():
            print("[ingest] downloading via yt-dlp ...")
            subprocess.run(
                [sys.executable, "-m", "yt_dlp", "-f",
                 "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080]",
                 "--merge-output-format", "mp4", "-o", str(out), src],
                check=True)
        return out
    p = Path(src).expanduser()
    if not p.exists():
        sys.exit(f"source not found: {p}")
    return p


def probe(path: Path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-show_entries", "stream=codec_type,width,height",
         "-of", "json", str(path)], capture_output=True, text=True, check=True)
    d = json.loads(r.stdout)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    return float(d["format"]["duration"]), v["width"], v["height"]


# ---------------------------------------------------------------- transcribe
def transcribe(src: Path, work: Path, start_s: float, scan_s: float,
               model_name: str):
    cache = work / f"transcript_{int(start_s)}_{int(scan_s)}_{model_name}.json"
    if cache.exists() and (work / (cache.name + ".done")).exists():
        print(f"[transcribe] cached: {cache.name}")
        return json.loads(cache.read_text())
    wav = work / "audio16k.wav"
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(start_s), "-i", str(src)]
    if scan_s > 0:
        cmd += ["-t", str(scan_s)]
    cmd += ["-vn", "-ac", "1", "-ar", "16000", str(wav)]
    subprocess.run(cmd, check=True)

    import wave as wavmod
    import numpy as np
    with wavmod.open(str(wav)) as wf:
        audio = np.frombuffer(wf.readframes(wf.getnframes()),
                              dtype=np.int16).astype(np.float32) / 32768.0

    from faster_whisper import WhisperModel
    print(f"[transcribe] faster-whisper '{model_name}' (cpu int8), Hindi, "
          f"{len(audio)/16000/60:.0f} min audio, 5-min chunks ...", flush=True)
    t0 = time.time()
    model = WhisperModel(model_name, device="cpu", compute_type="int8",
                         cpu_threads=2)
    out = []
    chunk_s = 300
    for off in range(0, int(len(audio) / 16000), chunk_s):
        part = audio[off * 16000:(off + chunk_s) * 16000]
        if len(part) < 16000 * 5:
            break
        segs, _info = model.transcribe(
            part, language="hi", beam_size=5, word_timestamps=True,
            vad_filter=True,
            initial_prompt="यह एक हिंदी पॉडकास्ट है। वक्ता हिंदी और "
                           "Hinglish में बात कर रहे हैं। ध्यान से सुनो, "
                           "यह गलती सब करते हैं।")
        for s in segs:
            words = [{"w": romanize_word(w.word.strip()),
                      "s": round(start_s + off + w.start, 2),
                      "e": round(start_s + off + w.end, 2)}
                     for w in (s.words or []) if w.word.strip()]
            if words:
                a, b = int(s.start * 16000), int(s.end * 16000)
                rms = float((part[a:b] ** 2).mean() ** 0.5) if b > a else 0.0
                out.append({"start": round(start_s + off + s.start, 2),
                            "end": round(start_s + off + s.end, 2),
                            "text": romanize_text(s.text.strip()),
                            "words": words,
                            "logprob": round(s.avg_logprob, 3),
                            "rms": round(rms, 4)})
        print(f"[transcribe] minute {off//60}-{(off+chunk_s)//60} done, "
              f"{len(out)} segments, {time.time()-t0:.0f}s elapsed",
              flush=True)
        cache.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"[transcribe] {len(out)} segments in {time.time()-t0:.0f}s")
    cache.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    (work / (cache.name + ".done")).write_text("ok")
    return out


# ---------------------------------------------------------------- moment selection
# Hook-signal word banks (Roman Hinglish, matched lowercase)
STRONG = {  # claims / warnings / stakes
    "galti": 3, "galat": 2, "dhyaan": 2, "important": 3, "zaroor": 2,
    "kabhi": 2, "hamesha": 2, "sabse": 2, "secret": 3, "trick": 3,
    "yaad": 1, "exam": 2, "marks": 2, "fail": 3, "pass": 1, "risk": 2,
    "problem": 2, "solution": 2, "warning": 3, "bacho": 2, "suno": 1,
    "dekho": 1, "samjho": 1, "matlab": 1, "actually": 1, "lekin": 1,
    "kyunki": 1, "isliye": 1, "agar": 1, "warna": 2, "nahi": 1,
}
QUESTION = {"kyun", "kaise", "kya", "kab", "kahan", "kaun", "kitna",
            "kitne", "why", "how", "what"}
STORY = {"ek", "baar", "student", "mere", "saath", "hua", "tha",
         "example", "maan", "lo", "socho", "imagine"}
FILLER = {"welcome", "subscribe", "channel", "like", "share", "comment",
          "hello", "namaste", "good", "morning", "video", "lecture"}
NUM_RE = re.compile(r"\d")


TURN = {"lekin", "phir", "tab", "achanak", "magar", "par", "uske", "baad"}
CONCLUDE = {"isliye", "matlab", "toh", "samjhe", "bas", "yahi", "sach"}
NEGATE = {"nahi", "galat", "rukho", "ruko", "mat", "kabhi", "bhool"}
EMOTION = {"darr", "khushi", "gussa", "rona", "hasna", "sharam", "garv",
           "dukh", "takleef", "mushkil", "asli", "sach", "zindagi",
           "maa", "papa", "ghar", "paisa", "sapna", "mehnat"}


def score_window(segs, rms_mean=0.05, rms_sd=0.02):
    """Score one candidate clip: hook, arc, emotion, energy, completeness."""
    text = " ".join(s["text"] for s in segs).lower()
    words = [w.strip(".,!?।") for w in text.split()]
    if len(words) < 40:
        return -1, {}
    dur = segs[-1]["end"] - segs[0]["start"]
    wps = len(words) / max(dur, 1)
    sig = {}
    # --- substance signals
    sig["numbers"] = min(len(NUM_RE.findall(text)), 4) * 1.5
    sig["strong"] = sum(STRONG.get(w, 0) for w in words) * 0.8
    sig["questions"] = sum(1 for w in words if w in QUESTION) * 1.5 \
        + text.count("?") * 2
    sig["emotion"] = sum(1 for w in words if w in EMOTION) * 1.2
    sig["story"] = sum(1 for w in words if w in STORY) * 0.4
    sig["filler"] = -sum(1 for w in words if w in FILLER) * 2.5
    # --- speech energy: pace + loudness peak (emotional high point)
    sig["pace"] = max(0.0, (wps - 1.8)) * 6
    peak = max((s.get("rms", 0) for s in segs), default=0)
    sig["loud_peak"] = max(0.0, (peak - rms_mean) / max(rms_sd, 1e-4)) * 1.5
    # --- hook: first ~3 seconds must stop the scroll
    first_words = []
    for s in segs:
        if s["start"] - segs[0]["start"] > 3.5:
            break
        first_words += [w.strip(".,!?।") for w in s["text"].lower().split()]
    sig["hook_open"] = (3.0 if any(NUM_RE.search(w) for w in first_words)
                        else 0) \
        + (2.5 if any(w in QUESTION for w in first_words) else 0) \
        + (2.0 if any(w in NEGATE for w in first_words) else 0) \
        + sum(STRONG.get(w, 0) for w in first_words) * 1.2
    # --- arc: a turn in the middle, a conclusion at the end
    mid = words[len(words) // 3: 2 * len(words) // 3]
    sig["arc_turn"] = 2.0 if any(w in TURN for w in mid) else 0
    tail = words[-12:]
    sig["arc_close"] = 2.0 if any(w in CONCLUDE for w in tail) else 0
    last = segs[-1]["text"].strip()
    sig["complete"] = 2.0 if last.endswith((".", "।", "!")) else -2.0
    # --- quality guards: repetition + transcription confidence
    sig["repetition"] = -(1 - len(set(words)) / len(words)) * 8
    lp = [s.get("logprob", -0.5) for s in segs]
    sig["confidence"] = (sum(lp) / len(lp) + 0.6) * 4
    sig["length"] = -abs(dur - 45) * 0.08
    return sum(sig.values()), sig


def pick_moments(segs, n_clips, min_dur=30, max_dur=60):
    """Sliding windows aligned to segment boundaries + non-max suppression."""
    rms_all = [s.get("rms", 0) for s in segs]
    rms_mean = sum(rms_all) / max(len(rms_all), 1)
    rms_sd = (sum((r - rms_mean) ** 2 for r in rms_all)
              / max(len(rms_all), 1)) ** 0.5
    cands = []
    for i in range(len(segs)):
        for j in range(i + 2, len(segs)):
            dur = segs[j]["end"] - segs[i]["start"]
            if dur > max_dur:
                break
            if dur >= min_dur:
                score, sig = score_window(segs[i:j + 1], rms_mean, rms_sd)
                if score > 0:
                    cands.append({"i": i, "j": j, "start": segs[i]["start"],
                                  "end": segs[j]["end"], "score": score,
                                  "signals": {k: round(v, 1)
                                              for k, v in sig.items()}})
    cands.sort(key=lambda c: -c["score"])
    picked = []
    for c in cands:
        if any(c["start"] < p["end"] and p["start"] < c["end"]
               for p in picked):
            continue
        picked.append(c)
        if len(picked) >= n_clips:
            break
    return sorted(picked, key=lambda c: c["start"])


def make_hook(segs):
    """Headline that earns the click: question > number > strong claim."""
    opening = " ".join(s["text"] for s in segs[:3])
    words = opening.split()
    # question in the opening -> use it, it opens a loop
    if "?" in opening:
        q = opening.split("?")[0].split(".")[-1].strip()
        if 3 <= len(q.split()) <= 9:
            gold = next((w for w in q.split() if NUM_RE.search(w)), None)
            q = " ".join(clean_word(w) for w in q.split())
            return q[:1].upper() + q[1:] + "?", gold
    # number-led claim
    for s in segs[:4]:
        if NUM_RE.search(s["text"]):
            w = s["text"].strip(" .,।").split()
            hook = " ".join(clean_word(x) for x in w[:8])
            gold = next((x for x in w if NUM_RE.search(x)), None)
            return hook[:1].upper() + hook[1:], gold
    first = segs[0]["text"].strip(" .,।").split()
    hook = " ".join(clean_word(x) for x in first[:7])
    gold = next((w for w in first
                 if w.lower().strip(".,!?") in STRONG), None)
    return hook[:1].upper() + hook[1:], gold


# ---------------------------------------------------------------- render
def reframe_filter(layout, w, h):
    if layout == "stack" and w > h:
        # 2-person split-screen podcast -> left person top, right bottom
        half = w // 2
        return ("[0:v]split=2[a][b];"
                f"[a]crop={half}:{h}:0:0,scale=1080:960[top];"
                f"[b]crop={half}:{h}:{half}:0,scale=1080:960[bot];"
                "[top][bot]vstack=inputs=2,setsar=1[bg]")
    if layout == "split" and w > h:
        # lecture layout: board on top, speaker bottom-left
        return ("[0:v]split=2[a][b];"
                "[a]crop=1450:1074:440:0,scale=1080:800[top];"
                "[b]crop=620:643:0:437,scale=1080:1120[bot];"
                "[top][bot]vstack=inputs=2,setsar=1[bg]")
    if layout == "blur":
        return ("[0:v]split=2[a][b];"
                "[a]scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,gblur=sigma=40[bg0];"
                "[b]scale=1080:-2[fg];"
                "[bg0][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[bg]")
    # centre crop 9:16 (talking head)
    cw = int(h * 9 / 16) // 2 * 2
    return (f"[0:v]crop={cw}:{h}:(in_w-{cw})/2:0,"
            "scale=1080:1920,setsar=1[bg]")


def render_clip(src, segs, moment, idx, outdir, layout, src_w, src_h):
    start, end = moment["start"], moment["end"]
    words = []
    for s in segs[moment["i"]:moment["j"] + 1]:
        for w in s["words"]:
            words.append({"w": clean_word(w["w"]),
                          "s": round(w["s"] - start, 2),
                          "e": round(w["e"] - start, 2)})
    hook, gold = make_hook(segs[moment["i"]:moment["j"] + 1])
    ass = outdir / f"clip{idx}.ass"
    # stack layout: captions low, over bottom speaker's chest, not the face
    marginv = 300 if layout == "stack" else 560
    house_captions.make_ass(str(ass), words, hook_text=hook, hook_gold=gold,
                            marginv=marginv)
    out = outdir / f"clip{idx}.mp4"
    fc = (reframe_filter(layout, src_w, src_h)
          + f";[bg]ass='{ass}':fontsdir='{FONTS}'[vout]")
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-ss", str(max(start - 0.15, 0)), "-to", str(end + 0.25),
           "-i", str(src), "-filter_complex", fc,
           "-map", "[vout]", "-map", "0:a",
           "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
           "-c:v", "libx264", "-crf", "19", "-preset", "medium",
           "-pix_fmt", "yuv420p", "-r", "30",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
           str(out)]
    t0 = time.time()
    subprocess.run(cmd, check=True)
    return out, hook, time.time() - t0


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="RatnaCrest AI auto-clipping MVP")
    ap.add_argument("source", help="local video file or YouTube URL")
    ap.add_argument("--clips", type=int, default=4)
    ap.add_argument("--scan-minutes", type=float, default=0,
                    help="only scan this many minutes (0 = whole video)")
    ap.add_argument("--start-minute", type=float, default=0)
    ap.add_argument("--layout", default="split",
                    choices=["split", "centre", "blur", "stack"])
    ap.add_argument("--model", default="small",
                    choices=["tiny", "base", "small", "medium"])
    ap.add_argument("--out", default=str(HERE / "output"))
    a = ap.parse_args()

    t_start = time.time()
    work = HERE / "work"; work.mkdir(exist_ok=True)
    outdir = Path(a.out); outdir.mkdir(parents=True, exist_ok=True)

    src = ingest(a.source, work)
    dur, w, h = probe(src)
    print(f"[source] {src.name}  {dur/60:.1f} min  {w}x{h}")

    segs = transcribe(src, work, a.start_minute * 60,
                      a.scan_minutes * 60, a.model)
    if not segs:
        sys.exit("no speech found in scan window")

    moments = pick_moments(segs, a.clips)
    print(f"[moments] engine picked {len(moments)}:")
    results = []
    for idx, m in enumerate(moments, 1):
        mm, ss = divmod(int(m["start"]), 60)
        print(f"  clip{idx}: {mm:02d}:{ss:02d}  {m['end']-m['start']:.0f}s"
              f"  score {m['score']:.1f}  {m['signals']}")
        out, hook, rt = render_clip(src, segs, m, idx, outdir,
                                    a.layout, w, h)
        print(f"           hook: {hook!r}  rendered in {rt:.0f}s -> {out}")
        results.append({"clip": str(out), "start": m["start"],
                        "end": m["end"], "score": round(m["score"], 1),
                        "signals": m["signals"], "hook": hook,
                        "text": " ".join(s["text"] for s in
                                         segs[m["i"]:m["j"] + 1])})
    (outdir / "moments.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1))
    print(f"[done] {len(results)} clips in {time.time()-t_start:.0f}s total")


if __name__ == "__main__":
    main()
