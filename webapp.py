#!/usr/bin/env python3
"""RatnaCrest AI — local web app (demo).

Paste a YouTube link or upload a video, pick clips/layout, watch progress,
preview + download finished Shorts. Stdlib only, runs on this VM.

  ~/workspace/.fwvenv/bin/python3 webapp.py [--port 8765]
Then open http://localhost:8765
"""
import argparse, cgi, json, shutil, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
JOBS = HERE / "jobs"
JOBS.mkdir(exist_ok=True)
LOGO = HERE.parent / "clipping-agency" / "branding" / \
    "ratnacrest-logo-final-s3-4k.png"

jobs = {}  # id -> {stage, pct, msg, clips[], error, dir}


def run_job(job_id, source, clips, layout, scan_minutes, start_minute):
    import sys
    sys.path.insert(0, str(HERE))
    import engine
    job = jobs[job_id]
    outdir = JOBS / job_id / "out"
    def progress(stage, pct, msg=""):
        job.update(stage=stage, pct=pct, msg=msg)
    try:
        results = engine.run(source, clips=clips, layout=layout,
                             scan_minutes=scan_minutes,
                             start_minute=start_minute,
                             out=str(outdir), progress=progress)
        job["clips"] = [{"file": Path(r["clip"]).name, "hook": r["hook"],
                         "score": r["score"], "asr": r["asr"],
                         "edit": r["edit"]} for r in results]
        job.update(stage="done", pct=100, msg="Clips taiyaar hain!")
    except Exception as e:  # surface honestly in the UI
        job.update(stage="error", error=str(e)[:500])


PAGE = """<!DOCTYPE html>
<html lang="hi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RatnaCrest AI — Auto-Clipping for Indian Creators</title>
<style>
:root{--navy:#0b1e3a;--navy2:#12294d;--gold:#f4c144;--ink:#eaf0fa;--mut:#9db2d0}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,Segoe UI,Roboto,sans-serif;
background:linear-gradient(160deg,var(--navy),#07142a);color:var(--ink)}
.wrap{max-width:980px;margin:0 auto;padding:28px 18px 70px}
header{display:flex;align-items:center;gap:16px}
header img{width:64px;height:64px;border-radius:14px;background:#fff;padding:4px}
h1{margin:0;font-size:30px}h1 span{color:var(--gold)}
.tag{color:var(--mut);margin:4px 0 0}
.badge{display:inline-block;background:var(--gold);color:#231a00;font-weight:700;
font-size:12px;padding:3px 10px;border-radius:99px;margin-left:8px;vertical-align:middle}
.card{background:var(--navy2);border:1px solid #24406e;border-radius:16px;
padding:22px;margin-top:22px}
label{font-size:13px;color:var(--mut);display:block;margin:14px 0 6px}
input[type=text],select,input[type=file]{width:100%;padding:12px;border-radius:10px;
border:1px solid #2c4a7d;background:#0a1c38;color:var(--ink);font-size:15px}
.row{display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px}
@media(max-width:640px){.row{grid-template-columns:1fr}}
button{margin-top:20px;width:100%;padding:15px;border:0;border-radius:12px;
background:var(--gold);color:#231a00;font-size:17px;font-weight:800;cursor:pointer}
button:disabled{opacity:.5;cursor:wait}
.bar{height:12px;background:#0a1c38;border-radius:99px;overflow:hidden;margin-top:16px}
.bar i{display:block;height:100%;width:0;background:var(--gold);transition:width .6s}
#msg{color:var(--mut);margin-top:10px;font-size:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:16px;margin-top:16px}
.clip{background:#0a1c38;border:1px solid #24406e;border-radius:14px;padding:10px}
.clip video{width:100%;border-radius:10px;aspect-ratio:9/16;background:#000}
.clip p{font-size:13px;margin:8px 2px;color:var(--ink)}
.clip small{color:var(--mut)}
.clip a{display:block;text-align:center;background:var(--gold);color:#231a00;
font-weight:700;padding:9px;border-radius:9px;text-decoration:none;margin-top:8px}
.pricing{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px}
.plan{background:#0a1c38;border:1px solid #24406e;border-radius:14px;padding:20px}
.plan.hot{border-color:var(--gold)}
.plan h3{margin:0 0 4px}.price{font-size:28px;font-weight:800;color:var(--gold)}
.plan ul{color:var(--mut);font-size:14px;padding-left:18px;line-height:1.7}
.feat{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin-top:16px}
.feat div{background:#0a1c38;border-radius:12px;padding:16px;font-size:14px;color:var(--mut)}
.feat b{color:var(--ink);display:block;margin-bottom:5px}
footer{color:var(--mut);font-size:13px;text-align:center;margin-top:36px}
</style></head><body><div class="wrap">
<header><img src="/logo.png" alt="RatnaCrest">
<div><h1>RatnaCrest <span>AI</span><span class="badge">DEMO</span></h1>
<p class="tag">Long Hindi/Hinglish video → viral Shorts, automatically.
Indian creators ke liye bana hai — English tools yahan fail hote hain.</p></div></header>

<div class="card">
<label>YouTube link paste karo</label>
<input type="text" id="url" placeholder="https://www.youtube.com/watch?v=...">
<label>ya video file upload karo</label>
<input type="file" id="file" accept="video/*">
<div class="row">
<div><label>Kitne clips?</label>
<select id="clips"><option>3</option><option selected>4</option><option>5</option></select></div>
<div><label>Video type</label>
<select id="layout">
<option value="stack" selected>Podcast (2 log)</option>
<option value="centre">Talking head (1 log)</option>
<option value="split">Lecture (board + teacher)</option>
<option value="blur">Blur background</option></select></div>
<div><label>Scan kitne minute?</label>
<select id="scan"><option value="15" selected>15 min (fast demo)</option>
<option value="30">30 min</option><option value="0">Poora video</option></select></div>
</div>
<button id="go" onclick="start()">✂️ Clips Banao</button>
<div class="bar"><i id="fill"></i></div>
<div id="msg"></div>
<div class="grid" id="results"></div>
</div>

<div class="feat">
<div><b>🎯 Best moments khud chunta hai</b>Hook-first brain: pehle 3 second mein hook nahi to moment reject. Clip 1 hamesha sabse best moment.</div>
<div><b>✂️ Raj Shamani-style editing</b>Tight speaker close-ups, zoom punch every 2-3s, silence cut, keyword pops, music bed. Faces kabhi stretch nahi hote — uniform scaling only, code mein guard hai.</div>
<div><b>🇮🇳 Hinglish captions</b>Roman Hinglish, word-by-word gold highlight — padhne mein aasan.</div>
<div><b>📱 Ready to post</b>1080×1920 Shorts, hook headline ke saath. Download karke seedha upload.</div>
</div>

<div class="card"><h2 style="margin-top:0">Pricing</h2>
<div class="pricing">
<div class="plan"><h3>Starter</h3><div class="price">₹999<span style="font-size:14px">/month</span></div>
<ul><li>30 clips / month</li><li>Hinglish captions</li><li>Hook headlines</li></ul></div>
<div class="plan hot"><h3>Creator ⭐</h3><div class="price">₹1,999<span style="font-size:14px">/month</span></div>
<ul><li>90 clips / month</li><li>Auto silence-cut + zooms</li><li>Music beds</li><li>Priority processing</li></ul></div>
<div class="plan"><h3>Agency</h3><div class="price">₹3,999<span style="font-size:14px">/month</span></div>
<ul><li>300 clips / month</li><li>Multiple channels</li><li>Team access</li></ul></div>
</div>
<p style="color:var(--mut);font-size:13px">Demo page hai — payment abhi live nahi hai.
Pehle 3 sample clips bilkul FREE.</p></div>

<footer>RatnaCrest AI · Made in India, for Indian creators</footer>
</div>
<script>
async function start(){
  const btn=document.getElementById('go'),msg=document.getElementById('msg');
  const url=document.getElementById('url').value.trim();
  const file=document.getElementById('file').files[0];
  if(!url && !file){msg.textContent='Pehle YouTube link ya video file do.';return;}
  btn.disabled=true;document.getElementById('results').innerHTML='';
  const fd=new FormData();
  fd.append('url',url); if(file) fd.append('file',file);
  fd.append('clips',document.getElementById('clips').value);
  fd.append('layout',document.getElementById('layout').value);
  fd.append('scan',document.getElementById('scan').value);
  msg.textContent='Job shuru ho raha hai...';
  const r=await fetch('/api/jobs',{method:'POST',body:fd});
  const {job_id}=await r.json();
  const timer=setInterval(async()=>{
    const j=await (await fetch('/api/jobs/'+job_id)).json();
    document.getElementById('fill').style.width=(j.pct||0)+'%';
    msg.textContent=(j.msg||j.stage||'')+(j.error?(' — '+j.error):'');
    if(j.stage==='done'||j.stage==='error'){
      clearInterval(timer);btn.disabled=false;
      if(j.clips) document.getElementById('results').innerHTML=j.clips.map(c=>
        `<div class="clip"><video controls src="/files/${job_id}/${c.file}"></video>
         <p>${c.hook}</p><small>score ${c.score} · ${c.edit.cut_dur}s ·
         ${c.edit.silence_removed}s silence kata</small>
         <a href="/files/${job_id}/${c.file}" download>⬇ Download</a></div>`).join('');
    }
  },2000);
}
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if path == "/logo.png" and LOGO.exists():
            return self._send(200, LOGO.read_bytes(), "image/png")
        if path.startswith("/api/jobs/"):
            job = jobs.get(path.split("/")[-1])
            if not job:
                return self._send(404, json.dumps({"error": "no job"}))
            return self._send(200, json.dumps(
                {k: job.get(k) for k in
                 ("stage", "pct", "msg", "clips", "error")}))
        if path.startswith("/files/"):
            parts = path.split("/")  # /files/<job>/<name>
            f = JOBS / parts[2] / "out" / Path(parts[3]).name
            if f.exists():
                return self._send(200, f.read_bytes(), "video/mp4")
            return self._send(404, json.dumps({"error": "no file"}))
        return self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        if urlparse(self.path).path != "/api/jobs":
            return self._send(404, json.dumps({"error": "not found"}))
        form = cgi.FieldStorage(
            fp=self.rfile, headers=self.headers,
            environ={"REQUEST_METHOD": "POST",
                     "CONTENT_TYPE": self.headers["Content-Type"]})
        job_id = uuid.uuid4().hex[:10]
        job_dir = JOBS / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        url = form.getvalue("url", "").strip()
        source = url
        if "file" in form and form["file"].filename:
            dest = job_dir / ("upload" + Path(form["file"].filename).suffix)
            with open(dest, "wb") as fh:
                shutil.copyfileobj(form["file"].file, fh)
            source = str(dest)
        jobs[job_id] = {"stage": "queued", "pct": 2, "msg": "Queue mein hai"}
        threading.Thread(
            target=run_job, daemon=True,
            args=(job_id, source, int(form.getvalue("clips", 4)),
                  form.getvalue("layout", "stack"),
                  float(form.getvalue("scan", 15)), 0)).start()
        return self._send(200, json.dumps({"job_id": job_id}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    print(f"RatnaCrest AI demo: http://localhost:{a.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
