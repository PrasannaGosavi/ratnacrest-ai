#!/usr/bin/env python3
"""RatnaCrest AI self-learning layer — all 3 levels, no model training.

Learning here = data that changes future behaviour:
  L1 feedback   : approve/reject + reason tags -> preference profile;
                  caption correction dictionary applied by ASR layer.
  L2 performance: hook-type classifier + scoring weights updated from
                  real views/retention with Bayesian smoothing (small
                  data cannot swing weights wildly).
  L3 style      : per-category style profiles + per-creator memory;
                  engine picks editing params by creator category.

Everything is plain JSON/JSONL in learning/ so a human can read and
edit what the engine "believes". Engine imports this module; every
loader fails soft to defaults so learning can never break a render.

CLI:
  python3 learning.py feedback --clip X --verdict approve|reject \
      --tags framing,hook --hook-type number --duration 42 \
      --face-width 0.41 --score 18.2 --note "..."
  python3 learning.py fix "heero akaadami" "Hero Academy"
  python3 learning.py performance --clip X --hook-type number \
      --views 1200 --retention 0.62
  python3 learning.py update-weights
  python3 learning.py stats
  python3 learning.py creator <name> --category podcaster \
      --set caption_fontsize=66
"""
import argparse, json, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LDIR = HERE / "learning"
HOOK_TYPES = ["number", "question", "story", "shock", "mistake",
              "secret", "list", "plain"]
REASON_TAGS = ["framing", "hook", "captions", "length", "moment",
               "audio", "other"]

DEFAULT_WEIGHTS = {t: 1.0 for t in HOOK_TYPES}
DEFAULT_PREFS = {
    "face_width_target": 0.42,     # learned: good clips 0.35-0.49
    "face_width_range": [0.35, 0.50],
    "face_cx_range": [0.40, 0.60],
    "clip_len_target_s": 45,
    "hook_must_land_s": 3.5,
}
DEFAULT_STYLE = {
    "category": "default",
    "clip_len_target_s": 45, "clip_len_min_s": 30, "clip_len_max_s": 60,
    "zoom_punch_every_s": 3.1, "zoom_punch_max": 1.06,
    "face_width_target": 0.42,
    "caption_fontsize": 62, "caption_marginv": 500,
    "hook_fontsize": 86, "keyword_pops_max": 4,
    "silence_max_gap_s": 0.35, "music_bpm": 95,
}


def _read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1),
                          encoding="utf-8")


def _append_jsonl(path, row):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **row}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def _read_jsonl(path):
    try:
        return [json.loads(ln) for ln in
                Path(path).read_text(encoding="utf-8").splitlines()
                if ln.strip()]
    except Exception:
        return []


# ---------------------------------------------------------- L1 captions
def caption_fixes():
    """{'phrase fixes': {...}, 'word fixes': {...}} lowercased keys."""
    d = _read_json(LDIR / "caption_fixes.json", {})
    return {"phrases": {k.lower(): v for k, v in
                        d.get("phrases", {}).items()},
            "words": {k.lower(): v for k, v in
                      d.get("words", {}).items()}}


def fix_word(word):
    """Single-word learned correction, or None."""
    return caption_fixes()["words"].get(word.lower().strip(".,!?।"))


def apply_caption_fixes(text):
    """Phrase-level learned corrections on a caption string.
    Longest phrase first, case-insensitive, word-boundary safe."""
    fixes = caption_fixes()["phrases"]
    for wrong in sorted(fixes, key=len, reverse=True):
        text = re.sub(r"(?i)(?<!\w)" + re.escape(wrong) + r"(?!\w)",
                      fixes[wrong], text)
    return text


def add_caption_fix(wrong, right):
    d = _read_json(LDIR / "caption_fixes.json",
                   {"phrases": {}, "words": {}})
    bucket = "phrases" if " " in wrong.strip() else "words"
    d.setdefault(bucket, {})[wrong.strip().lower()] = right.strip()
    d["updated"] = time.strftime("%Y-%m-%d")
    _write_json(LDIR / "caption_fixes.json", d)
    return bucket


# ---------------------------------------------------------- L1 feedback
def record_feedback(clip, verdict, tags=None, features=None, note="",
                    creator=None, category=None):
    tags = [t for t in (tags or []) if t in REASON_TAGS]
    row = _append_jsonl(LDIR / "feedback.jsonl", {
        "clip": clip, "verdict": verdict, "tags": tags,
        "features": features or {}, "note": note,
        "creator": creator, "category": category})
    recompute_preferences()
    return row


def recompute_preferences():
    """Preference profile from feedback. Approved clips pull targets
    toward their features; framing rejects widen the safety range.
    Needs >=3 samples before moving a target (no 1-clip superstition)."""
    rows = _read_jsonl(LDIR / "feedback.jsonl")
    prefs = dict(DEFAULT_PREFS)
    approved = [r for r in rows if r.get("verdict") == "approve"]
    # >0.55 = source already tight (Astro), not a preference signal
    fw = [r["features"]["face_width"] for r in approved
          if 0.30 <= r.get("features", {}).get("face_width", 0) <= 0.55]
    if len(fw) >= 3:
        prefs["face_width_target"] = round(
            min(0.50, max(0.35, sum(fw) / len(fw))), 3)
        prefs["face_width_range"] = [round(min(fw), 2),
                                     round(max(fw), 2)]
    dur = [r["features"]["duration_s"] for r in approved
           if r.get("features", {}).get("duration_s")]
    if len(dur) >= 3:
        prefs["clip_len_target_s"] = int(
            min(60, max(30, sum(dur) / len(dur))))
    tag_counts = {}
    for r in rows:
        if r.get("verdict") == "reject":
            for t in r.get("tags", []):
                tag_counts[t] = tag_counts.get(t, 0) + 1
    prefs["reject_tag_counts"] = tag_counts
    prefs["samples"] = {"feedback": len(rows),
                        "approved": len(approved),
                        "rejected": len(rows) - len(approved)}
    _write_json(LDIR / "preferences.json", prefs)
    return prefs


def preferences():
    p = _read_json(LDIR / "preferences.json", {})
    return {**DEFAULT_PREFS, **p}


# ----------------------------------------------------- L2 hook learning
_NUM = re.compile(r"\d|₹|%|crore|lakh|hazaar|hazar")
_Q = {"kyun", "kaise", "kya", "kab", "kahan", "kaun", "kitna", "kitne",
      "why", "how", "what", "which"}
_STORY = {"baar", "student", "example", "socho", "imagine", "hua",
          "tha", "kahani", "story", "ek", "din"}
_SHOCK = {"shocking", "hairan", "chunauti", "challenge", "band",
          "khatm", "barbaad", "fail", "rejected", "shattered",
          "danger", "warning", "risk", "darr", "sabse", "pehli"}
_MISTAKE = {"galti", "galat", "mistake", "bhool", "mat", "kabhi",
            "warna", "bacho", "dhyaan"}
_SECRET = {"secret", "raaz", "trick", "hack", "formula", "asli",
           "sach", "chhupa", "hidden"}
_LIST = {"tips", "tarike", "tareeke", "steps", "reasons", "wajah",
         "cheezein", "baatein", "rules", "points"}


def classify_hook(text):
    """Hook pattern of an opening line. Order = specificity."""
    low = " " + text.lower() + " "
    words = [w.strip(".,!?।") for w in text.lower().split()]
    if _NUM.search(text) and (any(w in _LIST for w in words)
                              or any(w.endswith(("yan", "yein", "ein"))
                                     and len(w) > 5 for w in words)):
        return "list"
    if any(w in _SECRET for w in words):
        return "secret"
    if any(w in _MISTAKE for w in words):
        return "mistake"
    if _NUM.search(text):
        return "number"
    if "?" in text or any(w in _Q for w in words[:6]):
        return "question"
    if any(w in _SHOCK for w in words):
        return "shock"
    if sum(w in _STORY for w in words) >= 2:
        return "story"
    return "plain"


def hook_weights():
    d = _read_json(LDIR / "weights.json", {})
    w = {**DEFAULT_WEIGHTS, **d.get("hook_type_weights", {})}
    return {t: float(min(1.6, max(0.5, w[t]))) for t in HOOK_TYPES}


def hook_bonus(text):
    """Score adjustment for a moment whose opening is `text`.
    weight 1.0 = neutral; learned winners get up to +6, losers -5."""
    return (hook_weights()[classify_hook(text)] - 1.0) * 10.0


def record_performance(clip, hook_type, views=None, retention=None,
                       creator=None, category=None, note=""):
    return _append_jsonl(LDIR / "performance.jsonl", {
        "clip": clip, "hook_type": hook_type, "views": views,
        "retention": retention, "creator": creator,
        "category": category, "note": note,
        "status": "measured" if views is not None else "pending"})


def update_weights(prior_strength=8.0, path=None):
    """Recompute hook weights from measured performance.

    Outcome per clip = log10(views+1), boosted by retention when
    known. Each type's mean is shrunk toward the global mean with a
    prior of `prior_strength` pseudo-clips, then mapped to a weight
    in [0.6, 1.5]. One viral clip cannot hijack the engine."""
    import math
    rows = [r for r in _read_jsonl(path or LDIR / "performance.jsonl")
            if r.get("views") is not None
            and r.get("hook_type") in HOOK_TYPES]
    if not rows:
        return {"updated": False, "reason": "no measured clips yet",
                "weights": hook_weights()}
    def outcome(r):
        o = math.log10(r["views"] + 1)
        if r.get("retention"):
            o *= 0.7 + 0.6 * float(r["retention"])
        return o
    global_mean = sum(outcome(r) for r in rows) / len(rows)
    weights, stats = {}, {}
    for t in HOOK_TYPES:
        tr = [r for r in rows if r["hook_type"] == t]
        if not tr:
            weights[t] = 1.0
            continue
        shrunk = (sum(outcome(r) for r in tr)
                  + prior_strength * global_mean) / (len(tr)
                                                     + prior_strength)
        ratio = shrunk / global_mean if global_mean else 1.0
        weights[t] = round(min(1.5, max(0.6, ratio)), 3)
        stats[t] = {"clips": len(tr),
                    "avg_views": int(sum(r["views"] for r in tr)
                                     / len(tr))}
    if path is None:  # synthetic/test runs never touch production
        _write_json(LDIR / "weights.json", {
            "hook_type_weights": weights, "stats": stats,
            "measured_clips": len(rows),
            "updated": time.strftime("%Y-%m-%d")})
    return {"updated": True, "weights": weights, "stats": stats}


# --------------------------------------------------------- L3 styles
def style_profile(category=None, creator=None):
    """Category profile, overridden by per-creator memory, with the
    learned face-width preference as the base."""
    style = dict(DEFAULT_STYLE)
    style["face_width_target"] = preferences()["face_width_target"]
    if category:
        style.update(_read_json(
            LDIR / "styles" / f"{category}.json", {}))
        style["category"] = category
    if creator:
        mem = _read_json(LDIR / "creators" /
                         f"{_slug(creator)}.json", {})
        style.update(mem.get("style_overrides", {}))
        if mem.get("category") and not category:
            base = _read_json(
                LDIR / "styles" / f"{mem['category']}.json", {})
            style = {**style, **base,
                     **mem.get("style_overrides", {})}
            style["category"] = mem["category"]
    return style


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def creator_memory(name, category=None, overrides=None, note=None):
    path = LDIR / "creators" / f"{_slug(name)}.json"
    mem = _read_json(path, {"name": name, "style_overrides": {},
                            "notes": []})
    if category:
        mem["category"] = category
    if overrides:
        mem["style_overrides"].update(overrides)
    if note:
        mem.setdefault("notes", []).append(
            {"ts": time.strftime("%Y-%m-%d"), "note": note})
    mem["updated"] = time.strftime("%Y-%m-%d")
    _write_json(path, mem)
    return mem


def stats():
    fb = _read_jsonl(LDIR / "feedback.jsonl")
    perf = _read_jsonl(LDIR / "performance.jsonl")
    fixes = caption_fixes()
    return {
        "feedback_rows": len(fb),
        "approved": sum(r.get("verdict") == "approve" for r in fb),
        "rejected": sum(r.get("verdict") == "reject" for r in fb),
        "caption_fixes": len(fixes["phrases"]) + len(fixes["words"]),
        "performance_rows": len(perf),
        "performance_measured": sum(r.get("views") is not None
                                    for r in perf),
        "hook_weights": hook_weights(),
        "preferences": preferences(),
        "styles": sorted(p.stem for p in
                         (LDIR / "styles").glob("*.json")),
        "creators": sorted(p.stem for p in
                           (LDIR / "creators").glob("*.json")),
    }


# ---------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser(description="RatnaCrest AI learning")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("feedback")
    f.add_argument("--clip", required=True)
    f.add_argument("--verdict", choices=["approve", "reject"],
                   required=True)
    f.add_argument("--tags", default="")
    f.add_argument("--hook-type", default=None)
    f.add_argument("--duration", type=float, default=None)
    f.add_argument("--face-width", type=float, default=None)
    f.add_argument("--score", type=float, default=None)
    f.add_argument("--creator", default=None)
    f.add_argument("--category", default=None)
    f.add_argument("--note", default="")
    x = sub.add_parser("fix"); x.add_argument("wrong"); x.add_argument("right")
    p = sub.add_parser("performance")
    p.add_argument("--clip", required=True)
    p.add_argument("--hook-type", choices=HOOK_TYPES, required=True)
    p.add_argument("--views", type=int, default=None)
    p.add_argument("--retention", type=float, default=None)
    p.add_argument("--creator", default=None)
    p.add_argument("--category", default=None)
    sub.add_parser("update-weights")
    sub.add_parser("stats")
    c = sub.add_parser("creator"); c.add_argument("name")
    c.add_argument("--category", default=None)
    c.add_argument("--set", action="append", default=[])
    c.add_argument("--note", default=None)
    a = ap.parse_args()
    if a.cmd == "feedback":
        feats = {k: v for k, v in
                 [("hook_type", a.hook_type), ("duration_s", a.duration),
                  ("face_width", a.face_width), ("score", a.score)]
                 if v is not None}
        print(json.dumps(record_feedback(
            a.clip, a.verdict,
            [t.strip() for t in a.tags.split(",") if t.strip()],
            feats, a.note, a.creator, a.category), ensure_ascii=False))
    elif a.cmd == "fix":
        print(f"saved {add_caption_fix(a.wrong, a.right)} fix: "
              f"{a.wrong!r} -> {a.right!r}")
    elif a.cmd == "performance":
        print(json.dumps(record_performance(
            a.clip, a.hook_type, a.views, a.retention,
            a.creator, a.category), ensure_ascii=False))
    elif a.cmd == "update-weights":
        print(json.dumps(update_weights(), ensure_ascii=False, indent=1))
    elif a.cmd == "stats":
        print(json.dumps(stats(), ensure_ascii=False, indent=1))
    elif a.cmd == "creator":
        ov = {}
        for kv in a.set:
            k, v = kv.split("=", 1)
            try:
                v = float(v) if "." in v else int(v)
            except ValueError:
                pass
            ov[k] = v
        print(json.dumps(creator_memory(a.name, a.category, ov, a.note),
                         ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
