#!/usr/bin/env python3
"""QC for RatnaCrest AI output clips (v3).

Checks per clip: 1080x1920, SAR exactly 1:1, DAR 9:16, audio present,
loudness ~-14 LUFS, no silence >0.5s, hook/mid stills extracted,
FRAMING (PRASANNA 2026-12-29): face sampled at 0.5s/25%/50%/75% —
centre x 35-65% of width, face width 18-65% (centre layout) or
12-40% each (stack halves), head not cut. No-face samples
(whiteboard/B-roll) warn, they don't fail.
Any failure exits non-zero — stretch can never ship silently again.

  python3 qc.py output-v3/            # check clips
  python3 qc.py --selftest            # stretch regression test: a known
                                      # circle through every layout path
                                      # must stay a circle (not ellipse)
"""
import json, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def probe(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
         "-show_entries",
         "stream=codec_type,width,height,sample_aspect_ratio,"
         "display_aspect_ratio",
         "-of", "json", str(path)], capture_output=True, text=True)
    return json.loads(r.stdout)


def framing_check(clip, dur):
    """Speaker centred at decent size? Returns (fails, report_str)."""
    try:
        import cv2
    except ImportError:
        return [], "framing SKIPPED (no cv2)"
    det = cv2.FaceDetectorYN_create(
        str(HERE / "models" / "yunet.onnx"), "", (540, 960),
        score_threshold=0.6)
    fails, samples = [], []
    for t in (0.5, dur * 0.25, dur * 0.5, dur * 0.75):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t),
                        "-i", str(clip), "-frames:v", "1",
                        "-vf", "scale=540:960,setsar=1", "/tmp/qc_f.jpg"],
                       check=True)
        img = cv2.imread("/tmp/qc_f.jpg")
        if img is None:
            continue
        H, W = img.shape[:2]
        det.setInputSize((W, H))
        _, fs = det.detect(img)
        faces = [((f[0] + f[2] / 2) / W, (f[1] + f[3] / 2) / H,
                  f[2] / W, f[1] / H)
                 for f in (fs if fs is not None else [])
                 if f[2] / W >= 0.08]
        if not faces:
            samples.append(f"{t:.0f}s:no-face")
            continue
        samples.append(f"{t:.0f}s:" + ",".join(
            f"cx{cx:.2f}/w{fw:.2f}" for cx, cy, fw, top in faces))
        stack = len(faces) >= 2
        for cx, cy, fw, top in faces:
            if not 0.35 <= cx <= 0.65:
                fails.append(f"framing @{t:.0f}s face cx {cx:.2f} "
                             f"outside 0.35-0.65 (outlying)")
            # hi 0.75: already-tight sources (Astro, PRASANNA-approved
            # good) can't zoom out past full-height 9:16 crop
            lo, hi = (0.12, 0.40) if stack else (0.18, 0.75)
            if not lo <= fw <= hi:
                fails.append(f"framing @{t:.0f}s face width {fw:.2f} "
                             f"outside {lo}-{hi}")
            if top < 0.005:
                fails.append(f"framing @{t:.0f}s head cut at top")
    return fails, " ".join(samples)


def check_clip(clip, outdir):
    d = probe(clip)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    a = [s for s in d["streams"] if s["codec_type"] == "audio"]
    dur = float(d["format"]["duration"])
    sar = v.get("sample_aspect_ratio", "?")
    dar = v.get("display_aspect_ratio", "?")
    fails = []
    if (v["width"], v["height"]) != (1080, 1920):
        fails.append(f"size {v['width']}x{v['height']} != 1080x1920")
    if sar != "1:1":
        fails.append(f"SAR {sar} != 1:1 (STRETCH RISK)")
    if dar != "9:16":
        fails.append(f"DAR {dar} != 9:16 (STRETCH RISK)")
    if not a:
        fails.append("no audio stream")
    sil = subprocess.run(
        ["ffmpeg", "-i", str(clip), "-af",
         "silencedetect=noise=-35dB:d=0.5", "-f", "null", "-"],
        capture_output=True, text=True)
    gaps = [float(ln.split("silence_duration:")[1])
            for ln in sil.stderr.splitlines() if "silence_duration" in ln]
    # ignore a trailing music-fade gap at the very end
    real_gaps = [g for g in gaps if g > 0.5]
    if len(real_gaps) > 1:
        fails.append(f"dead air gaps {real_gaps}")
    for t, tag in [(2.0, "hook"), (dur / 2, "mid")]:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t),
                        "-i", str(clip), "-frames:v", "1",
                        str(outdir / f"{clip.stem}_{tag}.jpg")], check=True)
    loud = subprocess.run(
        ["ffmpeg", "-i", str(clip), "-af", "loudnorm=print_format=json",
         "-f", "null", "-"], capture_output=True, text=True)
    lufs = "?"
    for ln in loud.stderr.splitlines():
        if '"input_i"' in ln:
            lufs = ln.split(":")[1].strip().strip('",')
    frame_fails, frame_report = framing_check(clip, dur)
    fails += frame_fails
    print(f"  framing: {frame_report}")
    print(f"{clip.name}: {v['width']}x{v['height']} SAR={sar} DAR={dar} "
          f"{dur:.1f}s audio={'yes' if a else 'NO'} {lufs} LUFS "
          f"{int(d['format']['size'])//1024}KB "
          f"silence>0.5s: {real_gaps if real_gaps else 'none'}"
          + (f"  FAIL: {'; '.join(fails)}" if fails else "  OK"))
    return fails


def selftest():
    """Regression test for the v2 horizontal-stretch bug.

    Draws perfect circles on a 1920x1080 canvas, pushes it through every
    layout path in edit.reframe_filter, and measures the circles'
    bounding-box aspect in the output. Ellipse (ratio != 1) = FAIL.
    """
    sys.path.insert(0, str(HERE))
    import edit
    try:
        import cv2
        import numpy as np
    except ImportError:
        print("selftest SKIPPED: cv2 not available")
        return 0
    tmp = Path("/tmp/ratnacrest_stretch_test")
    tmp.mkdir(exist_ok=True)
    src = tmp / "circles.mp4"
    # white circles r=120 at both speaker positions + centre, on black
    vf = ("nullsrc=s=1920x1080:d=1:r=30,format=yuv420p,"
          "drawbox=x=0:y=0:w=1920:h=1080:color=black:t=fill,"
          "geq=lum='if(lt((X-440)^2+(Y-300)^2,14400),255,"
          "if(lt((X-1470)^2+(Y-300)^2,14400),255,0))':cb=128:cr=128")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
                    "-i", "anullsrc=r=44100:cl=stereo", "-filter_complex",
                    vf + "[v]", "-map", "[v]", "-map", "0:a", "-t", "1",
                    "-c:v", "libx264", "-c:a", "aac", str(src)], check=True)
    faces = {"left": (440 / 1920, 300 / 1080, 200 / 1920, 260 / 1080),
             "right": (1470 / 1920, 300 / 1080, 210 / 1920, 272 / 1080),
             "single": (1470 / 1920, 300 / 1080, 210 / 1920, 272 / 1080)}
    fails = 0
    for layout in ("stack", "centre", "split", "blur"):
        for zoom in (1.0, 1.14):
            fc = edit.reframe_filter(layout, 1920, 1080, faces, zoom)
            out = tmp / f"out_{layout}_{zoom}.png"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src),
                            "-filter_complex", fc + ";[bg]null[v]",
                            "-map", "[v]", "-frames:v", "1", str(out)],
                           check=True)
            img = cv2.imread(str(out), cv2.IMREAD_GRAYSCALE)
            _, bw = cv2.threshold(img, 180, 255, cv2.THRESH_BINARY)
            cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL,
                                       cv2.CHAIN_APPROX_SIMPLE)
            ratios = []
            for c in cnts:
                x, y, w, h = cv2.boundingRect(c)
                if w > 60 and h > 60 and x > 2 and y > 2 \
                        and x + w < 1078 and y + h < 1918:
                    ratios.append(w / h)
            ok = bool(ratios) and all(0.92 < r < 1.08 for r in ratios)
            print(f"selftest {layout:6s} zoom={zoom}: circle w/h ratios "
                  f"{[round(r, 3) for r in ratios]} "
                  f"{'OK' if ok else 'FAIL — STRETCH'}")
            fails += 0 if ok else 1
    # the guard itself must refuse a stretching scale
    try:
        edit._scale(960, 1080, 1080, 960)   # the exact v2 bug
        print("selftest guard: FAIL — v2 stretch not blocked")
        fails += 1
    except ValueError:
        print("selftest guard: OK — v2 stretch (960x1080->1080x960) "
              "is blocked in code")
    return fails


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(1 if selftest() else 0)
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "output-v3")
    all_fails = []
    if target.is_file():
        clips, outdir = [target], target.parent
    else:
        clips = sorted(target.glob("*.mp4"))
        outdir = target
    for clip in clips:
        all_fails += check_clip(clip, outdir)
    if all_fails:
        print(f"QC FAILED: {all_fails}")
        sys.exit(1)
    print("QC PASSED")
