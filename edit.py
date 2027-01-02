"""RatnaCrest AI v3 — editing layer (Raj Shamani podcast-clip style).

Style rules (from the 2026-12-06 Raj Shamani breakdown reel + PRASANNA's
2026-12-28 feedback):
  1. HOOK FIRST — bold headline top, first seconds
  2. CUT EVERY BREATH — silence/dead-air auto-cut, hard cuts only
  3. CAPTIONS THAT TALK — big low-centre captions, gold word highlight
  4. B-ROLL ON THE NOUN — number/keyword pops matched to spoken words
  5. THE ZOOM PUNCH — tight speaker close-ups, hard zoom cuts every 2-3s
  6. SPEAKER CENTRED, DECENT SIZE (PRASANNA 2026-12-29, seeding clips):
     face centre x 40-60% of frame, face width ~35-45% (centre layout),
     head never cut, shoulders visible — medium close-up like the good
     DesiPod/Avinash/Astro clips, never outlying at an edge, never tiny.
     Face box is refreshed per piece (<=4s), not one median for a whole
     run; zoom punches zoom AROUND THE FACE, not the frame centre.
     No face (whiteboard / B-roll / graphic) -> content/blur layout,
     never a stale crop carried over from an earlier shot.

HARD RULE — NO STRETCH, EVER: every crop is computed FROM the target
aspect ratio and every scale goes through _scale(), which raises if the
crop aspect and output aspect differ. v2's stack layout cropped each
960x1080 half and scaled it to 1080x960 (27% horizontal stretch — fat
faces, elliptical mug logo). That class of bug now fails loudly in code
instead of shipping. setsar=1 is applied on every piece and final output.
"""
import hashlib, re, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLKIT = HERE.parent / "clipping-agency" / "toolkit"
sys.path.insert(0, str(TOOLKIT))
import captions as house_captions  # noqa: E402
import music as house_music        # noqa: E402

FONTS = TOOLKIT / "fonts"
STRONG_WORDS = {"galti", "galat", "important", "secret", "trick", "kabhi",
                "hamesha", "sabse", "zaroor", "warning", "fail", "risk",
                "dhyaan", "sach", "asli", "mushkil", "mehnat", "sapna"}

# ------------------------------------------------------- PRO SAMPLE style
# PRASANNA approved 2027-01-02 after Chris Hitchko declined a sample as
# "just close-up + captions" (do-not-contact). A paid sample must SHOW
# the editing: (1) hook text banner first 3s, (2) visible punch-in zoom
# on emphasis beats (alternating tight/wide, zoom around the face so the
# speaker stays centred), (3) graphic/stat cards timed to the spoken
# words they illustrate — never random stock/B-roll mismatch.
# House rules unchanged: centred speaker, uniform scaling only, captions
# match speech on chest, fresh music bed, no watermark, no SFX.
PRO_SAMPLE = {
    "hook_dur_s": 3.0,          # hook banner on screen, first seconds
    "hook_fontsize": 92,
    "zoom_punch_every_s": 2.4,  # picture change cadence
    "zoom_first": 1.10,         # opening punch
    "zoom_emphasis": 1.16,      # number/strong-word beats
    "zoom_mid": 1.08,           # alternate tight
    "zoom_wide": 1.0,           # alternate wide (contrast makes punch read)
    "zoom_stack_cap": 1.08,     # stack zooms whole frame: cap lower
    "visual_cards_max": 5,
    "visual_card_dur_s": 1.7,
}


# ------------------------------------------------- uniform-scale guard
def _even(n):
    return max(2, int(round(n / 2.0)) * 2)


def _scale(crop_w, crop_h, out_w, out_h):
    """ffmpeg scale string; RAISES on any non-uniform (stretching) scale."""
    if abs(crop_w / crop_h - out_w / out_h) > 0.015:
        raise ValueError(
            f"STRETCH BLOCKED: crop {crop_w}x{crop_h} "
            f"(ar {crop_w/crop_h:.3f}) -> {out_w}x{out_h} "
            f"(ar {out_w/out_h:.3f}) is not uniform scaling")
    return f"scale={out_w}:{out_h}:flags=lanczos,setsar=1"


def _crop_box(w, h, target_ar, face=None, tight=3.1, min_h_frac=0.60,
              face_frac=None):
    """Crop of exactly target_ar with the speaker CENTRED at decent size.

    face = (cx, cy, fw, fh) normalised, or None for centre crop.
    face_frac = desired face width as a fraction of crop width
    (0.35-0.45 = Raj Shamani medium close-up). Legacy `tight`
    (crop height / face height) still works when face_frac is None.
    Returns (crop_w, crop_h, x, y) all even, inside frame, with the
    whole face inside the crop whenever the source allows it: if the
    face sits near a source edge the crop WIDENS (zooms out) instead
    of cutting the face or leaving it outlying at the frame edge.
    """
    if face:
        fw_px, fh_px = face[2] * w, face[3] * h
        if face_frac:
            crop_w = fw_px / face_frac
            crop_h = crop_w / target_ar
        else:
            crop_h = fh_px * tight
            crop_w = crop_h * target_ar
        # decent-size clamps: never upscale a tiny crop into mush,
        # never wider/taller than the source
        crop_h = max(crop_h, h * min_h_frac)
        crop_w = crop_h * target_ar
        if crop_w > w:
            crop_w, crop_h = w, w / target_ar
        if crop_h > h:
            crop_h, crop_w = h, h * target_ar
        # face must fit with margin: widen (zoom out) if needed
        need_w = fw_px * 1.35
        if crop_w < need_w:
            crop_w = min(w, need_w)
            crop_h = min(h, crop_w / target_ar)
            crop_w = crop_h * target_ar
    else:
        crop_h = h
        crop_w = crop_h * target_ar
        if crop_w > w:
            crop_w, crop_h = w, w / target_ar
    crop_w, crop_h = _even(crop_w), _even(crop_h)
    crop_w = _even(crop_h * target_ar)
    if crop_w > w:
        crop_w = _even(w)
        crop_h = _even(crop_w / target_ar)
    if crop_h > h:
        crop_h = _even(h)
        crop_w = _even(crop_h * target_ar)
    if face:
        cx, cy = face[0] * w, face[1] * h
        x = cx - crop_w / 2
        # face centre on upper third, but keep headroom above the head
        y = cy - crop_h * 0.36
        head_top = cy - face[3] * h / 2
        y = min(y, head_top - crop_h * 0.05)
    else:
        x, y = (w - crop_w) / 2, (h - crop_h) / 2
    x = int(min(max(x, 0), w - crop_w))
    y = int(min(max(y, 0), h - crop_h))
    return crop_w, crop_h, x, y


# ------------------------------------------------------------ silence cut
def keep_segments(words, start, end, max_gap=0.35, pad=0.14):
    """Source-time ranges to keep: speech with pauses > max_gap removed."""
    if not words:
        return [(start, end)]
    segs, cur_s, cur_e = [], max(start, words[0]["s"] - pad), words[0]["e"]
    for w in words[1:]:
        if w["s"] - cur_e > max_gap:
            segs.append((cur_s, min(end, cur_e + pad)))
            cur_s = max(start, w["s"] - pad)
        cur_e = w["e"]
    segs.append((cur_s, min(end, cur_e + pad)))
    merged = []
    for s, e in segs:
        if merged and s - merged[-1][1] < 0.25:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    out = []
    for s, e in merged:
        if e - s < 0.5 and out:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


def remap_time(t, keeps):
    """Map a source timestamp onto the silence-cut timeline."""
    acc = 0.0
    for s, e in keeps:
        if t <= s:
            return acc
        if t <= e:
            return acc + (t - s)
        acc += e - s
    return acc


# ------------------------------------------------------------ face / shot
def _content_box(img):
    """Bounding box of non-background content (whiteboard writing,
    graphic text), normalised (cx, cy, w, h), or None if the frame
    is basically full-bleed content / empty."""
    import cv2
    import numpy as np
    small = cv2.resize(img, (320, 180))
    border = np.concatenate([small[0], small[-1], small[:, 0],
                             small[:, -1]]).astype(int)
    bg = np.median(border, axis=0)
    diff = np.abs(small.astype(int) - bg).max(axis=2)
    ys, xs = np.where(diff > 42)
    if len(xs) < 60:
        return None
    x0, x1 = np.percentile(xs, 1), np.percentile(xs, 99)
    y0, y1 = np.percentile(ys, 1), np.percentile(ys, 99)
    bw, bh = (x1 - x0) / 320, (y1 - y0) / 180
    if bw > 0.92 and bh > 0.85:
        return None  # full-frame content: plain blur layout is right
    return ((x0 + x1) / 640, (y0 + y1) / 360, bw, bh)


def layout_timeline(src, start, end, src_w, src_h, work, hint="stack"):
    """Per-second layout + face boxes from YuNet detection.

    Returns [(t0, t1, layout, faces)] in source time, runs capped at
    ~4s so the crop follows the speaker instead of one stale median
    for a whole shot (the 2026-12-29 seeding bug: speaker drifted to
    the frame edge). faces: normalised (cx, cy, fw, fh) boxes —
    'left'/'right' for stack, 'single' for centre, 'content' for
    no-face whiteboard/graphic shots. Tiny detections (logos on
    mugs!) are filtered; the tracked speaker is the face nearest the
    previous speaker position, so B-roll strangers don't steal the
    crop. No face -> content/blur, never a carried-over crop.
    """
    try:
        import cv2
    except ImportError:
        return [(start, end, hint, {})]
    frames_dir = Path(work) / f"frames_{int(start)}"
    frames_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-i", str(src),
         "-t", str(end - start), "-vf", "fps=1,scale=640:-2,setsar=1",
         str(frames_dir / "f%04d.jpg")], check=True)
    detector = cv2.FaceDetectorYN_create(
        str(HERE / "models" / "yunet.onnx"), "", (640, 360),
        score_threshold=0.7)
    decisions = []
    prev_cx = None
    for i, fp in enumerate(sorted(frames_dir.glob("f*.jpg"))):
        img = cv2.imread(str(fp))
        if img is None:
            continue
        H, W = img.shape[:2]
        detector.setInputSize((W, H))
        _, faces = detector.detect(img)
        boxes = []
        for f in (faces if faces is not None else []):
            x, y, fw, fh = f[0], f[1], f[2], f[3]
            if fw < W * 0.045 or fh < H * 0.07:
                continue  # mug-logo / poster false positives
            boxes.append(((x + fw / 2) / W, (y + fh / 2) / H,
                          fw / W, fh / H))
        boxes.sort(key=lambda b: b[0])
        left = [b for b in boxes if b[0] < 0.45]
        right = [b for b in boxes if b[0] > 0.55]
        big = max(boxes, key=lambda b: b[2] * b[3]) if boxes else None
        # two real people, both reasonably sized -> stack; a small
        # second face (B-roll / inset) must not force a split
        if (left and right and big and left[0][2] > 0.35 * big[2]
                and right[-1][2] > 0.35 * big[2]
                and hint != "centre"):
            decisions.append((start + i, "stack",
                              {"left": left[0], "right": right[-1]}))
            prev_cx = big[0]
        elif boxes:
            if prev_cx is not None:
                near = [b for b in boxes
                        if abs(b[0] - prev_cx) < 0.28
                        and b[2] > 0.45 * big[2]]
                speaker = (min(near, key=lambda b: abs(b[0] - prev_cx))
                           if near else big)
            else:
                speaker = big
            # tiny face = speaker is an inset / far away: show the
            # whole frame (blur/content) instead of a mushy zoom
            if speaker[2] < 0.055:
                cb = _content_box(img)
                decisions.append((start + i,
                                  "content" if cb else "blur",
                                  {"content": cb} if cb else {}))
            else:
                decisions.append((start + i, "centre",
                                  {"single": speaker}))
                prev_cx = speaker[0]
        else:
            cb = _content_box(img)
            if hint in ("split", "blur") and not cb:
                decisions.append((start + i, hint, {}))
            else:
                decisions.append((start + i,
                                  "content" if cb else "blur",
                                  {"content": cb} if cb else {}))
    if not decisions:
        return [(start, end, hint, {})]
    # smooth face positions over neighbours (no jitter), then build
    # runs: split on layout change AND every ~4s for a fresh median
    def median_faces(face_list):
        out = {}
        for key in ("left", "right", "single", "content"):
            vals = [f[key] for f in face_list if key in f and f[key]]
            if vals:
                out[key] = tuple(sorted(v[i] for v in vals)[len(vals) // 2]
                                 for i in range(4))
        return out

    runs = []
    for t, lay, faces in decisions:
        if (runs and runs[-1][2] == lay and t - runs[-1][1] <= 1.01
                and runs[-1][1] - runs[-1][0] < 4):
            runs[-1][1] = t + 1
            runs[-1][3].append(faces)
        else:
            runs.append([t, t + 1, lay, [faces]])
    # absorb <2s layout blips into the previous run (hard cuts only
    # on real shot changes, not one-frame detection flicker)
    clean = []
    for r in runs:
        if clean and r[1] - r[0] < 2 and r[2] != clean[-1][2]:
            clean[-1][1] = r[1]
            clean[-1][3] += [clean[-1][3][-1]] * len(r[3])
        else:
            clean.append(r)
    return [(max(s_, start), min(e_, end), lay, median_faces(fl))
            for s_, e_, lay, fl in clean if e_ > s_]


# ------------------------------------------------------------ reframe
def reframe_filter(layout, w, h, faces=None, zoom=1.0, tight=3.1,
                   face_frac=0.42, caption_band=0.0):
    """Filtergraph producing [bg] 1080x1920 from [0:v].

    UNIFORM SCALING ONLY — every crop is derived from its output aspect
    ratio and checked by _scale(). Faces/logos can never distort.
    Speaker is centred at decent size (face_frac of frame width);
    the zoom punch zooms around the FACE, capped so the face never
    exceeds ~58% of frame width.
    """
    faces = dict(faces or {})
    # Burned-in source captions: exclude the bottom caption_band fraction
    # of the source from every crop (double-caption fix, Nathan Latka
    # 2027-01-02). Face coords are renormalised to the usable area.
    inp = "[0:v]"
    prefix = ""
    if caption_band and 0 < caption_band < 0.45:
        usable_h = _even(h * (1.0 - caption_band))
        keep = usable_h / h
        faces = {k: ((v[0], v[1] / keep, v[2], v[3] / keep)
                     if v else v) for k, v in faces.items()}
        prefix = f"[0:v]crop={w}:{usable_h}:0:0,setsar=1[src];"
        inp, h = "[src]", usable_h
    if layout == "stack":
        zoom = min(zoom, PRO_SAMPLE["zoom_stack_cap"])
    face_out = None  # (cx, cy) of main face in 1080x1920 output, 0-1
    if layout == "stack" and w > h:
        parts = []
        for label, key in (("top", "right"), ("bot", "left")):
            f = faces.get(key)
            cw, ch, x, y = _crop_box(w, h, 1080 / 960, f,
                                     face_frac=0.30, min_h_frac=0.55)
            parts.append(f"[{label}0]crop={cw}:{ch}:{x}:{y},"
                         f"{_scale(cw, ch, 1080, 960)}[{label}]")
            if key == "right" and f:
                face_out = ((f[0] * w - x) / cw, (f[1] * h - y) / ch / 2)
        base = (f"{inp}split=2[top0][bot0];" + ";".join(parts) +
                ";[top][bot]vstack=inputs=2,setsar=1[stk]")
    elif layout in ("blur", "content"):
        # no speaker face: whole frame / content region as a band in
        # the upper-middle over a blurred backdrop — content big and
        # readable, captions clear below it, never a tiny centred strip
        cb = faces.get("content") if layout == "content" else None
        if cb:
            cw = min(w, max(cb[2] * w * 1.18, w * 0.42))
            ch = min(h, max(cb[3] * h * 1.5, cw * 0.42))
            x = int(min(max(cb[0] * w - cw / 2, 0), w - cw))
            y = int(min(max(cb[1] * h - ch / 2, 0), h - ch))
            fg = (f"[b]crop={_even(cw)}:{_even(ch)}:{x}:{y},"
                  f"scale=1080:-2,setsar=1[fg]")
        else:
            fg = "[b]scale=1080:-2,setsar=1[fg]"
        base = (f"{inp}split=2[a][b];"
                "[a]scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1,gblur=sigma=40,"
                "eq=brightness=-0.08[bg0];"
                + fg +
                r";[bg0][fg]overlay=(W-w)/2:max(240\,(H-h)*0.30),"
                "setsar=1[stk]")
    elif layout == "split" and w > h:  # lecture: board top, speaker bottom
        cw, ch, x, y = _crop_box(w, h, 1080 / 800, None, min_h_frac=0.95)
        top = (f"[a]crop={cw}:{ch}:{x}:0,"
               f"{_scale(cw, ch, 1080, 800)}[top]")
        face = faces.get("single") or faces.get("left")
        cw, ch, x, y = _crop_box(w, h, 1080 / 1120, face,
                                 face_frac=0.40, min_h_frac=0.55)
        bot = (f"[b]crop={cw}:{ch}:{x}:{y},"
               f"{_scale(cw, ch, 1080, 1120)}[bot]")
        base = (f"{inp}split=2[a][b];" + top + ";" + bot +
                ";[top][bot]vstack=inputs=2,setsar=1[stk]")
    elif layout == "pro":
        # PRO SAMPLE centre: speaker in upper 1080x1500 zone at decent
        # medium close-up (a full 9:16 crop of a landscape source makes
        # the face huge and leaves no room to punch in); lower zone is
        # a blurred extension carrying captions + visual cards.
        face = faces.get("single") or faces.get("right") or faces.get("left")
        cw, ch, x, y = _crop_box(w, h, 1080 / 1500, face,
                                 face_frac=face_frac, min_h_frac=0.80)
        base = (f"{inp}split=2[a][b];"
                f"[a]crop={cw}:{ch}:{x}:{y},"
                f"{_scale(cw, ch, 1080, 1500)}[top];"
                "[b]scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1,gblur=sigma=40,"
                "eq=brightness=-0.02:saturation=1.15[bg0];"
                "[bg0][top]overlay=0:0,setsar=1[stk]")
        if face:
            face_out = ((face[0] * w - x) / cw,
                        (face[1] * h - y) / ch * 1500 / 1920)
            zoom = min(zoom, 0.62 / max(face[2] * w / cw, 0.01))
    else:  # centre: one speaker, medium close-up centred on the face
        face = faces.get("single") or faces.get("right") or faces.get("left")
        cw, ch, x, y = _crop_box(w, h, 9 / 16, face,
                                 face_frac=face_frac, min_h_frac=0.62)
        base = (f"{inp}crop={cw}:{ch}:{x}:{y},"
                f"{_scale(cw, ch, 1080, 1920)}[stk]")
        if face:
            face_out = ((face[0] * w - x) / cw, (face[1] * h - y) / ch)
            # cap punch-in: face width after zoom <= ~58% of frame
            zoom = min(zoom, 0.58 / max(face[2] * w / cw, 0.01))
    if zoom > 1.001:
        zw, zh = _even(1080 * zoom), _even(1920 * zoom)
        if face_out:  # zoom around the face, keep it centred
            zx = int(min(max(face_out[0] * zw - 540, 0), zw - 1080))
            zy = int(min(max(face_out[1] * zh - 1920 * 0.36, 0),
                         zh - 1920))
        else:
            zx, zy = (zw - 1080) // 2, int((zh - 1920) * 0.30)
        base += (f";[stk]{_scale(1080, 1920, zw, zh)},"
                 f"crop=1080:1920:{zx}:{zy},setsar=1[bg]")
    else:
        base += ";[stk]null,setsar=1[bg]"
    return prefix + base


# ------------------------------------------------- keyword / number pops
def add_keyword_pops(ass_path, cap_words, max_pops=4):
    """Rule 4 (B-roll on the noun), engine version: big Anton pop of the
    spoken number / strong word, matched to the word timing."""
    text = Path(ass_path).read_text(encoding="utf-8")
    style = ("Style: Pop,Anton,118,&H44C1F4,&H44C1F4,&H000000,&H99000000,"
             "-1,0,0,0,100,100,1,0,3,14,0,8,70,70,880,1\n")
    text = text.replace("[Events]", style + "\n[Events]", 1)

    def ts(t):
        return f"{int(t//3600)}:{int(t%3600//60):02d}:{t%60:05.2f}"

    events, last = [], -10.0
    for w in cap_words:
        tok = w["w"].strip(".,!?।")
        is_num = any(c.isdigit() for c in tok)
        if w["s"] < 3.6 or w["s"] - last < 4.0 or len(events) >= max_pops:
            continue
        if is_num or tok.lower() in STRONG_WORDS:
            label = tok.upper()
            if is_num:
                label = re.sub(r"[^0-9/%.]", "", tok) or label
            events.append(
                f"Dialogue: 2,{ts(w['s'])},{ts(w['s'] + 0.95)},Pop,,0,0,0,,"
                f"{{\\fad(60,120)}}{label}")
            last = w["s"]
    if events:
        Path(ass_path).write_text(text.rstrip() + "\n" +
                                  "\n".join(events) + "\n",
                                  encoding="utf-8")
    return len(events)


def add_visual_cards(ass_path, cap_words, cards=None, max_cards=None):
    """PRO SAMPLE graphic layer: stat/keyword cards timed to the spoken
    words they illustrate (B-roll-on-the-noun without stock mismatch).

    cards: explicit [{match, label, sub?, dur?}] — match is a substring
    of a spoken word (first occurrence wins); label/sub must come from
    what is actually said, never invented. Without explicit cards, big
    number/strong-word cards are auto-built from the transcript.
    Cards sit lower frame (chest/blur zone, y~1260), clear of hook (top) and
    captions (bottom) and the speaker's chin. Fade in/out. No SFX.
    """
    max_cards = max_cards or PRO_SAMPLE["visual_cards_max"]
    text = Path(ass_path).read_text(encoding="utf-8")
    style = ("Style: Card,Anton,132,&H44C1F4,&H44C1F4,&H000000,&H99000000,"
             "-1,0,0,0,100,100,1,0,3,20,0,8,70,70,1260,1\n")
    text = text.replace("[Events]", style + "\n[Events]", 1)

    def ts(t):
        return f"{int(t//3600)}:{int(t%3600//60):02d}:{t%60:05.2f}"

    picks = []  # (start, label, sub, dur)
    if cards:
        for c in cards[:max_cards]:
            m = str(c["match"]).lower()
            hit = next((w for w in cap_words
                        if m in w["w"].lower().strip(".,!?")), None)
            if hit:
                picks.append((hit["s"], str(c["label"]).upper(),
                              str(c.get("sub", "")).upper(),
                              float(c.get("dur",
                                          PRO_SAMPLE["visual_card_dur_s"]))))
    else:
        last = -10.0
        for w in cap_words:
            tok = w["w"].strip(".,!?।")
            is_num = any(ch.isdigit() for ch in tok)
            if w["s"] - last < 4.0 or len(picks) >= max_cards:
                continue
            if is_num or tok.lower() in STRONG_WORDS:
                label = (re.sub(r"[^0-9/%.]", "", tok) or tok.upper()) \
                    if is_num else tok.upper()
                picks.append((w["s"], label, "",
                              PRO_SAMPLE["visual_card_dur_s"]))
                last = w["s"]
    events = []
    for start, label, sub, dur in sorted(picks):
        body = label
        if sub:
            body += r"\N{\fs46\1c&HFFFFFF&}" + sub
        events.append(
            f"Dialogue: 2,{ts(start)},{ts(start + dur)},Card,,0,0,0,,"
            r"{\fad(80,140)}"
            + body)
    if events:
        Path(ass_path).write_text(text.rstrip() + "\n" +
                                  "\n".join(events) + "\n",
                                  encoding="utf-8")
    return len(events)


# ------------------------------------------------------------ render
CHORD_SETS = [
    [("C", 4, [0, 4, 7]), ("G", 3, [0, 4, 7]), ("A", 3, [0, 3, 7]),
     ("F", 3, [0, 4, 7])],
    [("D", 4, [0, 3, 7]), ("B", 3, [0, 4, 7]), ("G", 3, [0, 4, 7]),
     ("A", 3, [0, 4, 7])],
    [("E", 4, [0, 3, 7]), ("C", 4, [0, 4, 7]), ("G", 3, [0, 4, 7]),
     ("D", 4, [0, 4, 7])],
    [("F", 3, [0, 4, 7]), ("C", 4, [0, 4, 7]), ("D", 4, [0, 3, 7]),
     ("B", 3, [0, 4, 7])],
]


def render_clip(src, segs, moment, idx, outdir, layout_hint, src_w, src_h,
                work, hook, hook_gold, music=True, style=None,
                pro_sample=False, source_caption_band=0.0,
                visual_cards=None):
    """segs = pass-2 (caption-quality) segments covering the moment.
    style = L3 learned profile (learning.style_profile); defaults
    reproduce the pre-learning behaviour exactly."""
    st = style or {}
    start, end = moment["start"], moment["end"]
    words = [w for s in segs for w in s["words"]
             if start - 0.3 <= w["s"] <= end + 0.3]
    words.sort(key=lambda w: w["s"])
    keeps = keep_segments(words, start, end,
                          max_gap=st.get("silence_max_gap_s", 0.35))
    runs = layout_timeline(src, start, end, src_w, src_h, work,
                           hint=layout_hint)
    pieces = []
    for ks, ke in keeps:
        for rs, re_, lay, faces in runs:
            s, e = max(ks, rs), min(ke, re_)
            if e - s > 0.2:
                pieces.append({"s": s, "e": e, "layout": lay,
                               "faces": faces})
    if not pieces:
        pieces = [{"s": start, "e": end, "layout": layout_hint,
                   "faces": {}}]
    # Rule 5: picture changes every ~2-3s — split long pieces at word
    # starts even when speech is dense (no silence to cut)
    split_pieces = []
    punch_every = (PRO_SAMPLE["zoom_punch_every_s"] if pro_sample
                   else st.get("zoom_punch_every_s", 3.1))
    for p in pieces:
        cur = p["s"]
        while p["e"] - cur > punch_every + 1.3:
            target = cur + punch_every
            gap_at = min((w["s"] for w in words
                          if target - 1.2 < w["s"] < target + 1.2),
                         default=target, key=lambda t: abs(t - target))
            split_pieces.append({**p, "s": cur, "e": gap_at})
            cur = gap_at
        split_pieces.append({**p, "s": cur})
    pieces = [p for p in split_pieces if p["e"] - p["s"] > 0.35]
    if pro_sample:
        for p in pieces:
            if p["layout"] == "centre":
                p["layout"] = "pro"
    # zoom punch: hook tightest, alternate tight/wide, emphasis tighter;
    # crop tightness also alternates so the reframe itself visibly cuts
    for i, p in enumerate(pieces):
        head = [w["w"].lower().strip(".,!?") for w in words
                if p["s"] <= w["s"] <= p["s"] + 1.0]
        emph = bool(head) and (head[0] in STRONG_WORDS
                               or any(c.isdigit() for c in head[0]))
        # decent-size framing around the LEARNED face-width target
        # (L1 preferences / L3 style); punch zooms around the face
        base_ff = st.get("face_width_target", 0.42)
        zmax = st.get("zoom_punch_max", 1.06)
        if pro_sample:
            # visible punch-in: tight/wide contrast, emphasis tightest;
            # reframe_filter zooms around the face + caps face width, so
            # the speaker stays centred and never cut
            if i == 0:
                p["zoom"], p["face_frac"] = (PRO_SAMPLE["zoom_first"],
                                             base_ff + 0.03)
            elif emph:
                p["zoom"], p["face_frac"] = (PRO_SAMPLE["zoom_emphasis"],
                                             base_ff + 0.05)
            elif i % 2:
                p["zoom"], p["face_frac"] = (PRO_SAMPLE["zoom_wide"],
                                             max(0.34, base_ff - 0.04))
            else:
                p["zoom"], p["face_frac"] = (PRO_SAMPLE["zoom_mid"],
                                             base_ff + 0.01)
        elif i == 0:
            p["zoom"], p["face_frac"] = min(1.05, zmax), base_ff + 0.02
        elif emph:
            p["zoom"], p["face_frac"] = zmax, base_ff + 0.03
        elif i % 2:
            p["zoom"], p["face_frac"] = 1.0, max(0.34, base_ff - 0.04)
        else:
            p["zoom"], p["face_frac"] = min(1.03, zmax), base_ff
    total_dur = sum(p["e"] - p["s"] for p in pieces)
    tmp = Path(work) / f"clip{idx}_pieces"
    tmp.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    piece_files = []
    for i, p in enumerate(pieces):
        pf = tmp / f"p{i:02d}.mp4"
        fc = reframe_filter(p["layout"], src_w, src_h, p["faces"],
                            p["zoom"], face_frac=p.get("face_frac", 0.42),
                            caption_band=source_caption_band)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-ss", str(p["s"]),
             "-to", str(p["e"]), "-i", str(src),
             "-filter_complex", fc + ";[bg]fps=30,format=yuv420p,"
             "setsar=1[v]",
             "-map", "[v]", "-map", "0:a", "-c:v", "libx264",
             "-crf", "18", "-preset", "veryfast", "-c:a", "aac",
             "-b:a", "192k", str(pf)], check=True)
        piece_files.append(pf)
    listf = tmp / "list.txt"
    listf.write_text("".join(f"file '{p}'\n" for p in piece_files))
    joined = tmp / "joined.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat",
                    "-safe", "0", "-i", str(listf), "-c", "copy",
                    str(joined)], check=True)
    # captions remapped onto the cut timeline — big, low-centre (Rule 3)
    cap_words = [{"w": w["w"], "s": round(remap_time(w["s"], keeps), 2),
                  "e": round(remap_time(w["e"], keeps), 2)} for w in words]
    # TinyASR gives many words a 0.04s span; never drop a spoken word
    for w in cap_words:
        w["e"] = max(w["e"], round(w["s"] + 0.08, 2))
    cap_words = [w for w in cap_words if w["e"] > w["s"]]
    marginv = 240 if pro_sample else (260 if layout_hint == "stack"
                                      else st.get("caption_marginv", 500))
    ass = Path(outdir) / f"clip{idx}.ass"
    house_captions.make_ass(
        str(ass), cap_words, hook_text=hook.upper(),
        hook_gold=(hook_gold.upper() if hook_gold else None),
        hook_dur=(PRO_SAMPLE["hook_dur_s"] if pro_sample else 3.2),
        fontsize=st.get("caption_fontsize", 62), marginv=marginv)
    _ass = ass.read_text(encoding="utf-8")
    _ass = _ass.replace("Style: Hook,Anton,96,",
                        "Style: Hook,Anton,"
                        f"{max(st.get('hook_fontsize', 86), PRO_SAMPLE['hook_fontsize']) if pro_sample else st.get('hook_fontsize', 86)},")
    _ass = _ass.replace("&HFFFFFF,&H44C1F4,&H000000,&H00000000,"
                        "-1,0,0,0,100,100,1,0,1,0,2,8,60,60,150,1",
                        "&HFFFFFF,&H44C1F4,&H000000,&H99000000,"
                        "-1,0,0,0,100,100,1,0,3,12,0,8,60,60,60,1")
    ass.write_text(_ass, encoding="utf-8")
    if pro_sample:
        pops = add_visual_cards(ass, cap_words, cards=visual_cards)
    else:
        pops = add_keyword_pops(ass, cap_words,
                                max_pops=st.get("keyword_pops_max", 4))
    out = Path(outdir) / f"clip{idx}.mp4"
    inputs = ["-i", str(joined)]
    if music:
        bed = tmp / "bed.wav"
        house_music.make_bed(str(bed), total_dur + 1,
                             CHORD_SETS[idx % len(CHORD_SETS)],
                             seed=(100 + idx * 7 +
                                   (int(hashlib.md5(hook.encode()).hexdigest()[:6],16) % 997
                                    if pro_sample else 0)),
                             bpm=st.get("music_bpm", 92) + idx * 3)
        inputs += ["-i", str(bed)]
        afilter = ("[0:a]asplit=2[voice][key];"
                   "[1:a]volume=0.55[bed];"
                   "[bed][key]sidechaincompress=threshold=0.02:ratio=8:"
                   "attack=20:release=400[ducked];"
                   "[voice][ducked]amix=inputs=2:duration=first:"
                   "normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
    else:
        afilter = "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    fc = (f"[0:v]ass='{ass}':fontsdir='{FONTS}',setsar=1[vout];" + afilter)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y"] + inputs +
        ["-filter_complex", fc, "-map", "[vout]", "-map", "[aout]",
         "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
         "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "160k",
         "-movflags", "+faststart", "-shortest", str(out)], check=True)
    meas = subprocess.run(
        ["ffmpeg", "-i", str(out), "-af", "loudnorm=print_format=json",
         "-f", "null", "-"], capture_output=True, text=True)
    for ln in meas.stderr.splitlines():
        if '"input_i"' in ln:
            lufs = float(ln.split(":")[1].strip().strip('",'))
            gain = -14.0 - lufs
            if abs(gain) > 1.0:
                fixed = tmp / "fixed.mp4"
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-i", str(out),
                     "-c:v", "copy", "-af", f"volume={gain:.1f}dB",
                     "-c:a", "aac", "-b:a", "160k",
                     "-movflags", "+faststart", str(fixed)], check=True)
                fixed.replace(out)
            break
    # clean intermediates: pieces/joined/bed eat disk quota fast
    for _f in piece_files + [joined, tmp / "bed.wav", listf]:
        try:
            Path(_f).unlink()
        except OSError:
            pass
    stats = {"pieces": len(pieces), "layouts": [p["layout"] for p in pieces],
             "zooms": [p["zoom"] for p in pieces], "keyword_pops": pops,
             "raw_dur": round(end - start, 1),
             "cut_dur": round(float(total_dur), 1),
             "silence_removed": round(float((end - start) - total_dur), 1),
             "pro_sample": pro_sample,
             "source_caption_band": source_caption_band}
    return out, stats, time.time() - t0
