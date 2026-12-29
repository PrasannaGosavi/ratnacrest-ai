#!/usr/bin/env python3
"""RatnaCrest AI v4 — auto-clipping engine for Indian creators.

One long Hindi/Hinglish video in -> ready-to-post vertical Shorts out,
edited like a human did them: silence-cut, punch-in zooms, shot-aware
reframing, ducked music bed, house karaoke captions.

Two-pass ASR: cheap small-model scan picks moments; a big model
(Groq whisper-large-v3 cloud, local large-v3-turbo fallback)
re-transcribes only the chosen windows for clean captions.

Usage:
  ~/workspace/.fwvenv/bin/python3 engine.py <video-file-or-youtube-url>
      [--clips 4] [--scan-minutes 15] [--start-minute 8]
      [--layout stack|split|centre|blur] [--out output-v4/] [--no-music]
"""
import argparse, json, re, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import asr
import edit
import learning
from asr import correct_word

_STYLE = learning.style_profile()  # L3: set per-run in run()

# ---------------------------------------------------------------- ingest
def ingest(src, work):
    if src.startswith(("http://", "https://")):
        out = Path(work) / "source.mp4"
        if not out.exists():
            print("[stage] download", flush=True)
            subprocess.run(
                [sys.executable, "-m", "yt_dlp", "-f",
                 "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/"
                 "best[height<=1080]", "--merge-output-format", "mp4",
                 "-o", str(out), src], check=True)
        return out
    p = Path(src).expanduser()
    if not p.exists():
        sys.exit(f"source not found: {p}")
    return p


def probe(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-show_entries", "stream=codec_type,width,height",
         "-of", "json", str(path)], capture_output=True, text=True,
        check=True)
    d = json.loads(r.stdout)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    return float(d["format"]["duration"]), v["width"], v["height"]


# ---------------------------------------------------------------- moments
STRONG = {"galti": 3, "galat": 2, "dhyaan": 2, "important": 3, "zaroor": 2,
          "kabhi": 2, "hamesha": 2, "sabse": 2, "secret": 3, "trick": 3,
          "yaad": 1, "exam": 2, "marks": 2, "fail": 3, "risk": 2,
          "problem": 2, "solution": 2, "warning": 3, "bacho": 2,
          "rejected": 3, "shattered": 2, "broken": 2, "offer": 2,
          "warna": 2, "nahi": 1, "sach": 2, "asli": 2}
QUESTION = {"kyun", "kaise", "kya", "kab", "kahan", "kaun", "kitna",
            "kitne", "why", "how", "what"}
STORY = {"baar", "student", "example", "socho", "imagine", "hua", "tha"}
FILLER = {"welcome", "subscribe", "channel", "like", "share", "comment",
          "hello", "namaste", "lecture"}
TURN = {"lekin", "phir", "tab", "achanak", "magar"}
CONCLUDE = {"isliye", "matlab", "samjhe", "bas", "yahi", "sach"}
NEGATE = {"nahi", "galat", "ruko", "mat", "kabhi", "bhool"}
EMOTION = {"darr", "khushi", "gussa", "rona", "sharam", "garv", "dukh",
           "takleef", "mushkil", "zindagi", "maa", "papa", "ghar",
           "paisa", "sapna", "mehnat"}
# Openings that only make sense with prior context — bad clip starts
DANGLING = {"toh", "aur", "lekin", "magar", "phir", "uske", "iske",
            "woh", "yeh", "isliye", "kyunki", "matlab", "haan", "hmm",
            "achha", "theek", "bilkul", "exactly", "right", "uski",
            "iski", "unke", "inke", "wahan", "wahaan", "yahan", "wohi",
            "yehi", "usi", "isi", "unhone", "inhone", "usne", "isne",
            "okay", "ok", "ji", "arre", "dekho", "suniye"}
NUM_RE = re.compile(r"\d")


def score_window(segs, rms_mean=0.05, rms_sd=0.02):
    text = " ".join(s["text"] for s in segs).lower()
    words = [w.strip(".,!?।") for w in text.split()]
    if len(words) < 40:
        return -1, {}
    dur = segs[-1]["end"] - segs[0]["start"]
    wps = len(words) / max(dur, 1)
    sig = {}
    sig["numbers"] = min(len(NUM_RE.findall(text)), 4) * 1.5
    sig["strong"] = sum(STRONG.get(w, 0) for w in words) * 0.8
    sig["questions"] = sum(1 for w in words if w in QUESTION) * 1.5 \
        + text.count("?") * 2
    sig["emotion"] = sum(1 for w in words if w in EMOTION) * 1.2
    sig["story"] = sum(1 for w in words if w in STORY) * 0.4
    sig["filler"] = -sum(1 for w in words if w in FILLER) * 2.5
    sig["pace"] = min(6.0, max(0.0, (wps - 1.8)) * 6)
    peak = max((s.get("rms", 0) for s in segs), default=0)
    sig["loud_peak"] = max(0.0, (peak - rms_mean) / max(rms_sd, 1e-4)) * 1.5
    first_words = [w["w"].lower().strip(".,!?।")
                   for s in segs for w in s.get("words", [])
                   if w["s"] - segs[0]["start"] <= 3.5]
    if not first_words:
        first_words = words[:8]
    sig["hook_open"] = (3.0 if any(NUM_RE.search(w) for w in first_words)
                        else 0) \
        + (2.5 if any(w in QUESTION for w in first_words) else 0) \
        + (2.0 if any(w in NEGATE for w in first_words) else 0) \
        + sum(STRONG.get(w, 0) for w in first_words) * 1.2
    # v3 brain: the first 3 seconds decide everything (Raj Shamani
    # rule 1). No hook in the opening = heavy penalty, slow/filler/
    # context-dependent openings are rejected by score.
    sig["standalone"] = -7.0 if words and words[0] in DANGLING else 2.0
    if sig["hook_open"] <= 0:
        sig["no_hook"] = -7.0
    open_wps = len(first_words) / 3.5
    sig["slow_open"] = -5.0 if open_wps < 1.4 else (2.0 if open_wps > 2.2
                                                    else 0)
    sig["filler_open"] = -6.0 if any(w in FILLER for w in first_words[:6]) \
        else 0
    # stutter / repeated bigram in the opening = fragment, not a hook
    head = words[:12]
    bigrams = list(zip(head, head[1:]))
    sig["stutter"] = -5.0 if len(bigrams) != len(set(bigrams)) else 0
    # inside-references anywhere early need prior context
    sig["inside_ref"] = -1.5 * sum(1 for w in words[:15] if w in DANGLING)
    mid = words[len(words) // 3: 2 * len(words) // 3]
    sig["arc_turn"] = 2.0 if any(w in TURN for w in mid) else 0
    sig["arc_close"] = 3.0 if any(w in CONCLUDE for w in words[-12:]) else 0
    last = segs[-1]["text"].strip()
    sig["complete"] = 3.0 if last.endswith((".", "।", "!", "?")) else -4.0
    sig["repetition"] = -(1 - len(set(words)) / len(words)) * 8
    _eng = {"the","was","and","then","when","went","score","science",
            "standard","english","teacher","student","school","about",
            "writing","rejected","interview","final","round","academy",
            "subject","subjects"}
    _alpha = [w for w in words if w.isalpha() and len(w) >= 4]
    _garbled = [w for w in _alpha if w not in asr.CORE and w not in _eng]
    sig["garble"] = -14.0 * (len(_garbled) / max(len(_alpha), 1))
    lp = [s.get("logprob", -0.5) for s in segs]
    sig["confidence"] = (sum(lp) / len(lp) + 0.6) * 4
    sig["length"] = -abs(dur - _STYLE.get("clip_len_target_s", 45)) * 0.08
    # L2: learned hook-type weight on the opening line
    opening = " ".join(s["text"] for s in segs[:2])
    sig["hook_learned"] = learning.hook_bonus(opening)
    return sum(sig.values()), sig


def pick_moments(segs, n_clips, min_dur=30, max_dur=60):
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


def _clause(words, max_words=8):
    """First complete clause from words: strip dangling opener, cut at
    clause punctuation, reject fragments/repeats. Returns str or None."""
    w = list(words)
    while w and w[0].lower().strip(".,!?") in DANGLING:
        w = w[1:]
    if len(w) < 3:
        return None
    cut = min(len(w), max_words)
    for i, x in enumerate(w[:max_words + 1]):
        if i >= 5 and x.endswith((",", ".")):
            cut = i + 1
            break
    hook = " ".join(correct_word(x) for x in w[:cut]).strip(" ,।")
    toks = hook.lower().split()
    if len(toks) < 4 or len(set(toks)) < len(toks) * 0.7:
        return None  # fragment or stutter ("sabse hain, sabse hain")
    if toks[-1].strip(".,!?") in DANGLING or toks[-1].isdigit():
        return None  # dangling ending ("Ham ek 10", "...kisi poone ki")
    return hook[:1].upper() + hook[1:]


def make_hook(segs):
    """Headline that earns the click. Every clause in the opening is a
    candidate; number/question/strong-claim clauses win, garbled ASR
    clauses lose. Always a complete clause, never a fragment."""
    cands = []
    for si, s in enumerate(segs[:5]):
        for part in re.split(r"[.!?\u0964]", s["text"]):
            hook = _clause(part.strip(" ,\u0964").split(), 9)
            if not hook:
                continue
            toks = hook.lower().split()
            score = 0.0
            if any(NUM_RE.search(t) for t in toks):
                score += 4
            if any(t.strip(".,!?") in QUESTION for t in toks):
                score += 3
            score += sum(STRONG.get(t.strip(".,!?"), 0) for t in toks)
            score -= 2.5 * sum(1 for t in toks if t.isalpha()
                               and len(t) >= 5 and t not in asr.CORE)
            score -= si * 0.7
            score -= abs(len(toks) - 6) * 0.3
            cands.append((score, hook))
    if cands:
        cands.sort(key=lambda c: -c[0])
        hook = cands[0][1]
        gold = next((w for w in hook.split() if NUM_RE.search(w)), None) or \
            next((w for w in hook.split()
                  if w.lower().strip(".,!?") in STRONG), None)
        return hook, gold
    return "Ye baat har student ko sunni chahiye", None


# ---------------------------------------------------------------- main
def run(source, clips=4, scan_minutes=0, start_minute=0, layout="stack",
        out=None, music=True, progress=None, category=None,
        creator=None):
    global _STYLE
    _STYLE = learning.style_profile(category, creator)
    print(f"[learning] style={_STYLE.get('category')} "
          f"len_target={_STYLE.get('clip_len_target_s')}s "
          f"face_target={_STYLE.get('face_width_target')} "
          f"hook_weights={learning.hook_weights()}", flush=True)
    def say(stage, pct, msg=""):
        print(f"[stage] {stage} {pct} {msg}", flush=True)
        if progress:
            progress(stage, pct, msg)
    t_start = time.time()
    work = HERE / "work"; work.mkdir(exist_ok=True)
    outdir = Path(out) if out else HERE / "output-v4"
    outdir.mkdir(parents=True, exist_ok=True)

    say("ingest", 5)
    src = ingest(source, work)
    dur, w, h = probe(src)
    print(f"[source] {src.name} {dur/60:.1f} min {w}x{h}", flush=True)

    say("scan", 15, "poora video sun raha hai (Groq large-v3)")
    segs = asr.transcribe_scan(src, work, start_minute * 60,
                               scan_minutes * 60, "small")
    if not segs:
        sys.exit("no speech found in scan window")

    say("moments", 40, "best moments chun raha hai")
    candidates = sorted(pick_moments(
        segs, clips + 3,
        min_dur=_STYLE.get("clip_len_min_s", 30),
        max_dur=_STYLE.get("clip_len_max_s", 60)),
        key=lambda c: -c["score"])  # spares if ASR loops
    backend = asr.caption_backend()
    print(f"[asr] caption backend: {backend}", flush=True)
    # Phase A: caption every clip first, then unload the ASR model so the
    # edit phase has RAM headroom (small VM).
    captioned, moments = [], []
    for m in candidates:
        idx = len(moments) + 1
        mm, ss = divmod(int(m["start"]), 60)
        print(f"  clip{idx}: {mm:02d}:{ss:02d} {m['end']-m['start']:.0f}s "
              f"score {m['score']:.1f} {m['signals']}", flush=True)
        say("captions", 40 + int(25 * idx / max(clips + 3, 1)),
            f"clip {idx} ke captions (bada model)")
        cap_segs, label = asr.transcribe_window(
            src, work, m["start"], m["end"], backend=backend,
            tag=f"clip{idx}")
        if asr.is_loop(cap_segs):
            print(f"  clip{idx}: ASR loop, moment skip karke agla "
                  f"candidate le raha hai", flush=True)
            continue
        # re-score on the clean caption transcript: the scan model
        # garbles Hinglish, so its hook signals miss real hooks
        rescore, _ = score_window(cap_segs)
        m["scan_score"] = round(m["score"], 1)
        m["score"] = round(0.35 * m["score"] + 0.65 * rescore, 1)
        print(f"           rescore {rescore:.1f} -> final {m['score']}",
              flush=True)
        moments.append(m)
        captioned.append((cap_segs, label))
    # clip1 must be genuinely the best moment of the window (v3):
    # rank by final score and keep only the requested count
    order = sorted(range(len(moments)),
                   key=lambda i: -moments[i]["score"])[:clips]
    moments = [moments[i] for i in order]
    captioned = [captioned[i] for i in order]
    asr._MODEL_CACHE.clear()
    import gc; gc.collect()
    results = []
    for idx, (m, (cap_segs, label)) in enumerate(
            zip(moments, captioned), 1):
        hook, gold = make_hook(cap_segs)
        say("edit", 65 + int(30 * idx / max(len(moments), 1)),
            f"clip {idx} edit ho raha hai")
        out_path, stats, rt = edit.render_clip(
            src, cap_segs, m, idx, outdir, layout, w, h, work,
            hook, gold, music=music, style=_STYLE)
        print(f"           hook: {hook!r} asr={label} {stats} "
              f"rendered {rt:.0f}s -> {out_path}", flush=True)
        results.append({"clip": str(out_path), "start": m["start"],
                        "end": m["end"], "score": round(m["score"], 1),
                        "signals": m["signals"], "hook": hook,
                        "hook_type": learning.classify_hook(hook),
                        "category": _STYLE.get("category"),
                        "creator": creator,
                        "asr": label, "edit": stats,
                        "text": " ".join(s["text"] for s in cap_segs)})
    (outdir / "moments.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1))
    say("done", 100, f"{len(results)} clips taiyaar")
    print(f"[done] {len(results)} clips in {time.time()-t_start:.0f}s",
          flush=True)
    return results


def main():
    ap = argparse.ArgumentParser(description="RatnaCrest AI v4")
    ap.add_argument("source", help="local video file or YouTube URL")
    ap.add_argument("--clips", type=int, default=4)
    ap.add_argument("--scan-minutes", type=float, default=0)
    ap.add_argument("--start-minute", type=float, default=0)
    ap.add_argument("--layout", default="stack",
                    choices=["split", "centre", "blur", "stack"])
    ap.add_argument("--model", default="small",
                    help="(v1 compat; scan model)")
    ap.add_argument("--out", default=str(HERE / "output-v4"))
    ap.add_argument("--no-music", action="store_true")
    ap.add_argument("--category", default=None,
                    help="L3 style: teacher|podcaster|coach|finance|"
                         "fitness|spiritual")
    ap.add_argument("--creator", default=None,
                    help="per-creator learned style memory")
    a = ap.parse_args()
    run(a.source, clips=a.clips, scan_minutes=a.scan_minutes,
        start_minute=a.start_minute, layout=a.layout, out=a.out,
        music=not a.no_music, category=a.category, creator=a.creator)


if __name__ == "__main__":
    main()
