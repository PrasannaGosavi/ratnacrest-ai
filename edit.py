"""RatnaCrest AI v3 — editing layer (Raj Shamani podcast-clip style).

Style rules (from the 2026-12-06 Raj Shamani breakdown reel + PRASANNA's
2026-12-28 feedback):
  1. HOOK FIRST — bold headline top, first seconds
  2. CUT EVERY BREATH — silence/dead-air auto-cut, hard cuts only
  3. CAPTIONS THAT TALK — big low-centre captions, gold word highlight
  4. B-ROLL ON THE NOUN — number/keyword pops matched to spoken words
  5. THE ZOOM PUNCH — tight speaker close-ups, hard zoom cuts every 2-3s

HARD RULE — NO STRETCH, EVER: every crop is computed FROM the target
aspect ratio and every scale goes through _scale(), which raises if the
crop aspect and output aspect differ. v2's stack layout cropped each
960x1080 half and scaled it to 1080x960 (27% horizontal stretch — fat
faces, elliptical mug logo). That class of bug now fails loudly in code
instead of shipping. setsar=1 is applied on every piece and final output.
"""
import re, subprocess, sys, time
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


def _crop_box(w, h, target_ar, face=None, tight=3.1, min_h_frac=0.60):
    """Largest/tight crop of exactly target_ar, centred on the face.

    face = (cx, cy, fw, fh) normalised, or None for centre crop.
    tight = crop height as a multiple of face height (smaller = tighter
    close-up). Returns (crop_w, crop_h, x, y) all even, inside frame.
    """
    if face:
        crop_h = min(h, max(h * min_h_frac, face[3] * h * tight))
    else:
        crop_h = h
    crop_w = crop_h * target_ar
    if crop_w > w:
        crop_w, crop_h = w, w / target_ar
    if crop_h > h:
        crop_h, crop_w = h, h * target_ar
    crop_w, crop_h = _even(crop_w), _even(crop_h)
    # re-derive one side so aspect stays exact after even-rounding
    crop_w = _even(crop_h * target_ar)
    if crop_w > w:
        crop_w = _even(w)
        crop_h = _even(crop_w / target_ar)
    if face:
        cx, cy = face[0] * w, face[1] * h
        x = cx - crop_w / 2
        y = cy - crop_h * 0.36          # eyes on upper third, Shamani-style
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
def layout_timeline(src, start, end, src_w, src_h, work, hint="stack"):
    """Per-second layout + face boxes from YuNet detection.

    Returns [(t0, t1, layout, faces)] in source time. faces is a dict
    with normalised (cx, cy, fw, fh) boxes: 'left'/'right' for stack,
    'single' for centre. Tiny detections (logos on mugs!) are filtered.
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
        if left and right:
            decisions.append((start + i, "stack",
                              {"left": left[0], "right": right[-1]}))
        elif boxes:
            big = max(boxes, key=lambda b: b[2] * b[3])
            decisions.append((start + i, "centre", {"single": big}))
        else:
            decisions.append((start + i, None, {}))
    if not decisions:
        return [(start, end, hint, {})]
    last_lay, last_faces = hint, {}
    filled = []
    for t, lay, faces in decisions:
        if lay is None:
            lay, faces = last_lay, last_faces
        else:
            last_lay, last_faces = lay, faces
        filled.append([t, lay, faces])
    runs = []
    for t, lay, faces in filled:
        if runs and runs[-1][2] == lay and t - runs[-1][1] <= 1.01:
            runs[-1][1] = t + 1
            runs[-1][3].append(faces)
        else:
            runs.append([t, t + 1, lay, [faces]])
    clean = []
    for r in runs:
        if clean and r[1] - r[0] < 2:
            clean[-1][1] = r[1]
            clean[-1][3] += r[3]
        else:
            clean.append(r)

    def median_faces(face_list):
        out = {}
        for key in ("left", "right", "single"):
            vals = [f[key] for f in face_list if key in f]
            if vals:
                out[key] = tuple(sorted(v[i] for v in vals)[len(vals) // 2]
                                 for i in range(4))
        return out

    return [(max(s, start), min(e, end), lay, median_faces(fl))
            for s, e, lay, fl in clean if e > s]


# ------------------------------------------------------------ reframe
def reframe_filter(layout, w, h, faces=None, zoom=1.0, tight=3.1):
    """Filtergraph producing [bg] 1080x1920 from [0:v].

    UNIFORM SCALING ONLY — every crop is derived from its output aspect
    ratio and checked by _scale(). Faces/logos can never distort.
    """
    faces = faces or {}
    if layout == "stack" and w > h:
        # guest (right) on top, host (left) below — Shamani split style,
        # each half a tight 9:8 close-up cropped AROUND that face
        parts = []
        for label, key in (("top", "right"), ("bot", "left")):
            cw, ch, x, y = _crop_box(w, h, 1080 / 960,
                                     faces.get(key), tight=tight)
            parts.append(f"[{label}0]crop={cw}:{ch}:{x}:{y},"
                         f"{_scale(cw, ch, 1080, 960)}[{label}]")
        base = ("[0:v]split=2[top0][bot0];" + ";".join(parts) +
                ";[top][bot]vstack=inputs=2,setsar=1[stk]")
    elif layout == "blur":
        base = ("[0:v]split=2[a][b];"
                "[a]scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1,gblur=sigma=40[bg0];"
                "[b]scale=1080:-2,setsar=1[fg];"
                "[bg0][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[stk]")
    elif layout == "split" and w > h:  # lecture: board top, speaker bottom
        cw, ch, x, y = _crop_box(w, h, 1080 / 800, None, min_h_frac=0.95)
        top = (f"[a]crop={cw}:{ch}:{x}:0,"
               f"{_scale(cw, ch, 1080, 800)}[top]")
        face = faces.get("single") or faces.get("left")
        cw, ch, x, y = _crop_box(w, h, 1080 / 1120, face, tight=tight + 0.6)
        bot = (f"[b]crop={cw}:{ch}:{x}:{y},"
               f"{_scale(cw, ch, 1080, 1120)}[bot]")
        base = ("[0:v]split=2[a][b];" + top + ";" + bot +
                ";[top][bot]vstack=inputs=2,setsar=1[stk]")
    else:  # centre: one speaker, tight full-frame close-up on the face
        face = faces.get("single") or faces.get("right") or faces.get("left")
        cw, ch, x, y = _crop_box(w, h, 9 / 16, face, tight=tight + 0.9,
                                 min_h_frac=0.94)
        base = (f"[0:v]crop={cw}:{ch}:{x}:{y},"
                f"{_scale(cw, ch, 1080, 1920)}[stk]")
    if zoom > 1.001:
        zw, zh = _even(1080 * zoom), _even(1920 * zoom)
        zx, zy = (zw - 1080) // 2, int((zh - 1920) * 0.30)
        base += (f";[stk]{_scale(1080, 1920, zw, zh)},"
                 f"crop=1080:1920:{zx}:{zy},setsar=1[bg]")
    else:
        base += ";[stk]null,setsar=1[bg]"
    return base


# ------------------------------------------------- keyword / number pops
def add_keyword_pops(ass_path, cap_words):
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
        if w["s"] < 3.6 or w["s"] - last < 4.0 or len(events) >= 4:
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
                work, hook, hook_gold, music=True):
    """segs = pass-2 (caption-quality) segments covering the moment."""
    start, end = moment["start"], moment["end"]
    words = [w for s in segs for w in s["words"]
             if start - 0.3 <= w["s"] <= end + 0.3]
    words.sort(key=lambda w: w["s"])
    keeps = keep_segments(words, start, end)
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
    for p in pieces:
        cur = p["s"]
        while p["e"] - cur > 4.4:
            target = cur + 3.1
            gap_at = min((w["s"] for w in words
                          if target - 1.2 < w["s"] < target + 1.2),
                         default=target, key=lambda t: abs(t - target))
            split_pieces.append({**p, "s": cur, "e": gap_at})
            cur = gap_at
        split_pieces.append({**p, "s": cur})
    pieces = [p for p in split_pieces if p["e"] - p["s"] > 0.35]
    # zoom punch: hook tightest, alternate tight/wide, emphasis tighter;
    # crop tightness also alternates so the reframe itself visibly cuts
    for i, p in enumerate(pieces):
        head = [w["w"].lower().strip(".,!?") for w in words
                if p["s"] <= w["s"] <= p["s"] + 1.0]
        emph = bool(head) and (head[0] in STRONG_WORDS
                               or any(c.isdigit() for c in head[0]))
        if i == 0:
            p["zoom"], p["tight"] = 1.10, 2.9
        elif emph:
            p["zoom"], p["tight"] = 1.14, 2.8
        elif i % 2:
            p["zoom"], p["tight"] = 1.0, 3.5
        else:
            p["zoom"], p["tight"] = 1.07, 3.0
    total_dur = sum(p["e"] - p["s"] for p in pieces)
    tmp = Path(work) / f"clip{idx}_pieces"
    tmp.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    piece_files = []
    for i, p in enumerate(pieces):
        pf = tmp / f"p{i:02d}.mp4"
        fc = reframe_filter(p["layout"], src_w, src_h, p["faces"],
                            p["zoom"], p["tight"])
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
    cap_words = [w for w in cap_words if w["e"] > w["s"] + 0.05]
    marginv = 260 if layout_hint == "stack" else 500  # bottom speaker chest, never over a face
    ass = Path(outdir) / f"clip{idx}.ass"
    house_captions.make_ass(str(ass), cap_words, hook_text=hook.upper(),
                            hook_gold=(hook_gold.upper()
                                       if hook_gold else None),
                            fontsize=62, marginv=marginv)
    _ass = ass.read_text(encoding="utf-8")
    _ass = _ass.replace("Style: Hook,Anton,96,", "Style: Hook,Anton,86,")
    _ass = _ass.replace("&HFFFFFF,&H44C1F4,&H000000,&H00000000,"
                        "-1,0,0,0,100,100,1,0,1,0,2,8,60,60,150,1",
                        "&HFFFFFF,&H44C1F4,&H000000,&H99000000,"
                        "-1,0,0,0,100,100,1,0,3,12,0,8,60,60,60,1")
    ass.write_text(_ass, encoding="utf-8")
    pops = add_keyword_pops(ass, cap_words)
    out = Path(outdir) / f"clip{idx}.mp4"
    inputs = ["-i", str(joined)]
    if music:
        bed = tmp / "bed.wav"
        house_music.make_bed(str(bed), total_dur + 1,
                             CHORD_SETS[idx % len(CHORD_SETS)],
                             seed=100 + idx * 7, bpm=92 + idx * 3)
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
             "silence_removed": round(float((end - start) - total_dur), 1)}
    return out, stats, time.time() - t0
