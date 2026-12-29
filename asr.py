"""RatnaCrest AI v4 — transcription layer.

Groq whisper-large-v3 (cloud) is the primary backend for BOTH passes:
  Pass 1 (scan):    whole window -> moment picking on a clean transcript.
  Pass 2 (caption): chosen clip windows -> captions the viewer reads.

The Groq key lives in Muse's Secure Vault and reaches requests through
the custom.groq connector surrogate (never in env, never printed). A
standalone GROQ_API_KEY env var also works outside Muse. If Groq is
unreachable or rate-limited, everything falls back cleanly to the local
models (scan: small; caption: large-v3-turbo -> medium -> small).

All output words are Roman Hinglish, dictionary-corrected, word-timestamped.
"""
import hashlib, json, os, re, subprocess, sys, time
from pathlib import Path

from romanize import romanize_text, romanize_word, clean_word

HERE = Path(__file__).resolve().parent

PROMPT = ("यह एक हिंदी पॉडकास्ट है। वक्ता हिंदी और Hinglish में बात कर रहे हैं, "
          "बीच-बीच में English शब्द भी आते हैं जैसे student, exam, school, "
          "teacher, English, speaking, confidence, practice, grammar. "
          "ध्यान से सुनो। यह गलती सब करते हैं। सबसे important बात यह है।")

# ------------------------------------------------------------- vocab fix
# Core Hinglish vocabulary: conservative distance-1 correction target list.
CORE = set("""hai hain tha thi the hoga hogi hote hota hoti karna karte karta karti
karke kiya kiye kar raha rahi rahe gaya gayi gaye aaya aayi aaye chahiye
sakta sakti sakte padta padti dena lena hona hone wala wali wale mein main
mujhe mera meri mere hum aap aapka aapki aapko tum tumhara woh yeh ye is
us iska uska iski uski in un kya kyun kaise kab kahan kaun kitna kitne
nahi kabhi hamesha bahut bohot thoda zyada kam sab sabse kuch koi har ek
do teen chaar paanch pehla dusra teesra baat baatein log bachche bachcha
student students teacher school college exam exams marks padhai padhna
padhate seekhna sikhana sikho seekho samajh samajhna samjha samjho galti
galat sahi theek accha achha bura important zaroor dhyaan yaad bhool
problem solution question answer english hindi speaking confidence practice
grammar vocabulary lecture video videos channel subscribe dost dosto bhai
zindagi mehnat sapna paisa ghar maa papa family time saal mahina din
roz daily aaj kal abhi phir lekin magar kyunki isliye agar toh bhi hi
aur ya matlab actually basically literally seriously honestly sach sachmein
lagta lagti lagte bolna bolte bolti bola boli suno dekho socho maano
chalo shuru start end last first next new purana naya chhota bada lamba
mushkil aasan easy hard simple secret trick formula method technique
result results success fail pass topper rank percentage score improve
improvement level basic advance advanced beginner fluent fluency words
sentence sentences pronunciation accent listening reading writing speaking
interview job jobs career business paisa paise rupaye lakh crore hazar
free course courses class classes online offline coaching academy institute
parents parent bachpan jawani budhapa shaadi rishta pyaar dost yaar
khushi dukh darr gussa sharam garv takleef pareshaani tension stress
soch sochna samajhdari akal dimag dil mann mann mein andar bahar upar
neeche saamne peeche aage pehle baad saath bina liye taraf wajah kaaran
koshish try effort mehnat lagan junoon passion maksad goal target
""".split())

FIXUPS2 = {
    "naheen": "nahi", "nahin": "nahi", "bhee": "bhi", "hee": "hi",
    "kyaa": "kya", "kyon": "kyun", "karate": "karte", "karata": "karta",
    "hotaa": "hota", "hotee": "hoti", "chaahiye": "chahiye",
    "samajhaa": "samjha", "galatee": "galti", "bachche": "bachche",
    "bachcho": "bachchon", "bachchon": "bachchon", "padhaana": "padhana",
    "padhaate": "padhate", "sikhaana": "sikhana", "bolatee": "bolti",
    "bolata": "bolta", "lagata": "lagta", "lagatee": "lagti",
    "aataa": "aata", "aatee": "aati", "jaataa": "jata", "jaatee": "jati",
    "rahaa": "raha", "rahee": "rahi", "gayaa": "gaya", "aayaa": "aaya",
    "kiyaa": "kiya", "diyaa": "diya", "liyaa": "liya", "huaa": "hua",
    "thaa": "tha", "thee": "thi", "mein": "mein", "men": "mein",
    "se": "se", "ko": "ko", "kaa": "ka", "kee": "ki", "ke": "ke",
    "vaala": "wala", "vaalee": "wali", "vaale": "wale",
    "vah": "woh", "yah": "yeh", "yahaan": "yahan", "vahaan": "wahan",
    "kuchh": "kuch", "sachch": "sach", "achchha": "achha",
    "achchhee": "achhi", "mushkil": "mushkil", "zaroor": "zaroor",
    "dhyaan": "dhyaan", "gyaan": "gyan", "vigyaan": "vigyan",
    "chaate": "chahte", "chaata": "chahta", "chaati": "chahti",
    "uthaana": "uthana", "mainne": "maine", "usake": "uske",
    "isake": "iske", "kisake": "kiske", "unake": "unke",
    "akyaadamikali": "academically", "akadamikali": "academically",
    "tootoriyal": "tutorial", "tutooriyal": "tutorial",
    "spors": "score", "skors": "score", "vaal": "wala", "vaa": "hua",
    "padha": "padha", "padhaaya": "padhaya", "padhaayi": "padhai",
    "samajhaaya": "samjhaya", "bataaya": "bataya", "dikhaaya": "dikhaya",
    "karaaya": "karaya", "banaaya": "banaya", "laaya": "laya",
    "jaaya": "jaya", "khaaya": "khaya", "peeya": "piya",
    "sabjekt": "subject", "sabjekts": "subjects", "teechar": "teacher",
    "tooshan": "tuition", "tooshun": "tuition", "hom": "home",
    "akaadamik": "academic", "akaadamiklee": "academically",
    "postendard": "post standard", "istandard": "standard",
    "iskool": "school", "istaaf": "staff", "istudent": "student",
    "dete": "dete", "lete": "lete", "kehte": "kehte",
    "rehte": "rehte", "sehte": "sehte", "behte": "behte",
    "parhaana": "padhana", "parhana": "padhana", "parhaate": "padhate",
    "sabaskraaib": "subscribe", "bhaut": "bahut", "kyoonki": "kyunki",
    "kyoon": "kyun", "vaheer": "wahi", "inishali": "initially",
    "inishalli": "initially", "inishaali": "initially", "ej": "age", "kijaai": "kijiye",
    "umr": "umr", "thera": "terah", "saal": "saal",
    # v4: spellings Groq large-v3 + romanize produce
    "doktar": "doctor", "chaahata": "chahta", "chaahati": "chahti",
    "chaahate": "chahte", "padhaani": "padhani", "padhaaoge": "padhaoge",
    "padhaaunga": "padhaunga", "achchhe": "achhe", "achchha": "achha",
    "hamaare": "hamare", "hamaara": "hamara", "hamaari": "hamari",
    "likhin": "lekin", "bhaasha": "bhasha", "tavaani": "Tawani",
    "karate-karate": "karte-karte", "badhaata": "padhata",
    "badhate": "padhate", "prashn": "prashn", "keval": "keval",
    "chaahiye": "chahiye", "chaahte": "chahte", "samajhaaya": "samjhaya",
    "ekjaam": "exam", "pord": "board", "roope": "rupee",
    "poone": "Pune", "vark": "work", "bilkula": "bilkul",
    "kamaana": "kamana", "chaahoongi": "chahungi", "pahale": "pehle",
    "haali": "haal", "manosh": "Manoj", "aasheesh": "Ashish",
}


def _dist1(a, b):
    """True if edit distance <= 1."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        return sum(x != y for x, y in zip(a, b)) <= 1
    if la > lb:
        a, b, la, lb = b, a, lb, la
    i = j = diff = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1; j += 1
        else:
            diff += 1; j += 1
            if diff > 1:
                return False
    return True


def correct_word(w):
    """Clean one romanized word: learned fixes (L1), fixups, then
    conservative vocab correction."""
    if not w or any(c.isdigit() for c in w):
        return w
    try:
        import learning
        learned = learning.fix_word(w)
        if learned:
            punct = ""
            while w and w[-1] in ".,!?।":
                punct = w[-1] + punct
                w = w[:-1]
            return learned + punct
    except Exception:
        pass
    punct = ""
    while w and w[-1] in ".,!?।":
        punct = w[-1] + punct
        w = w[:-1]
    if not w:
        return punct
    cap = w[:1].isupper()
    low = clean_word(w).lower()
    low = FIXUPS2.get(low, low)
    if low not in CORE and len(low) >= 5 and low.isalpha():
        cands = [c for c in CORE
                 if abs(len(c) - len(low)) <= 1 and c[:1] == low[:1]
                 and _dist1(low, c)]
        if len(cands) == 1:
            low = cands[0]
    return (low[:1].upper() + low[1:] if cap else low) + punct


def correct_text(text):
    try:
        import learning
        text = learning.apply_caption_fixes(text)  # phrases first
    except Exception:
        pass
    return " ".join(correct_word(w) for w in text.split())


# ------------------------------------------------------------- audio utils
def extract_wav(src, out, start_s=0.0, dur_s=0.0):
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(start_s), "-i", str(src)]
    if dur_s > 0:
        cmd += ["-t", str(dur_s)]
    cmd += ["-vn", "-ac", "1", "-ar", "16000", str(out)]
    subprocess.run(cmd, check=True)
    return out


def _load_wav(path):
    import wave
    import numpy as np
    with wave.open(str(path)) as wf:
        return np.frombuffer(wf.readframes(wf.getnframes()),
                             dtype=np.int16).astype(np.float32) / 32768.0


# ------------------------------------------------------------- backends
_MODEL_CACHE = {}


def _local_model(name):
    if name not in _MODEL_CACHE:
        from faster_whisper import WhisperModel
        # local_files_only: HF network checks hang on throttled links;
        # models are pre-downloaded into the cache
        _MODEL_CACHE[name] = WhisperModel(
            name, device="cpu", compute_type="int8", cpu_threads=3,
            local_files_only=True)
    return _MODEL_CACHE[name]


def is_loop(segs):
    """Whisper repetition hallucination: same phrase over and over.

    Short windows: unique-word ratio. Long transcripts naturally have a
    low ratio, so there we look for repeated segment text instead."""
    words = [w["w"].lower().strip(".,!?।") for s in segs for w in s["words"]]
    if len(words) < 20:
        return False
    if len(words) <= 600:
        return len(set(words)) / len(words) < 0.35
    texts = [s["text"].strip().lower() for s in segs if s["text"].strip()]
    if len(texts) < 10:
        return False
    repeats = sum(1 for a, b in zip(texts, texts[1:]) if a == b)
    return repeats / len(texts) > 0.2 or \
        len(set(texts)) / len(texts) < 0.5


def _transcribe_local(audio, offset_s, model_name, retry=False):
    model = _local_model(model_name)
    segs, _ = model.transcribe(
        audio, language="hi", beam_size=5, word_timestamps=True,
        vad_filter=True, condition_on_previous_text=not retry,
        temperature=[0.2, 0.4, 0.6] if retry else [0.0, 0.2, 0.4],
        repetition_penalty=1.15, no_repeat_ngram_size=3,
        initial_prompt=PROMPT)
    out = []
    for s in segs:
        words = [{"w": correct_word(romanize_word(w.word.strip())),
                  "s": round(offset_s + w.start, 2),
                  "e": round(offset_s + w.end, 2)}
                 for w in (s.words or []) if w.word.strip()]
        if not words:
            continue
        a, b = int(s.start * 16000), int(s.end * 16000)
        rms = float((audio[a:b] ** 2).mean() ** 0.5) if b > a else 0.0
        out.append({"start": round(offset_s + s.start, 2),
                    "end": round(offset_s + s.end, 2),
                    "text": correct_text(romanize_text(s.text.strip())),
                    "words": words,
                    "logprob": round(s.avg_logprob, 3),
                    "rms": round(rms, 4)})
    return out


# ------------------------------------------------------------- Groq cloud
GROQ_MODEL = "whisper-large-v3"
# Cloudflare in front of api.groq.com rejects non-browser agents with
# 403 error 1010 — a browser User-Agent is mandatory (verified live).
_GROQ_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
_GROQ_OK = None  # cached availability probe


class GroqError(RuntimeError):
    pass


def _groq_opener():
    import urllib.request
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None  # never follow redirects with the credential
    return urllib.request.build_opener(NoRedirect)


def _groq_auth(req):
    """Attach the key: Secure Vault surrogate inside Muse, else env."""
    if os.environ.get("GROQ_API_KEY"):
        req.add_header("Authorization",
                       f"Bearer {os.environ['GROQ_API_KEY']}")
        return
    sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
    from dynamic_credentials import add_surrogate_to_request
    add_surrogate_to_request(req, "custom.groq",
                             allowed_hosts=["api.groq.com"])


def groq_available():
    """True if a Groq credential is reachable (probed once, cached)."""
    global _GROQ_OK
    if _GROQ_OK is not None:
        return _GROQ_OK
    if os.environ.get("GROQ_API_KEY"):
        _GROQ_OK = True
        return True
    try:
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import dynamic_credential_entry
        dynamic_credential_entry("custom.groq")
        _GROQ_OK = True
    except Exception:
        _GROQ_OK = False
    return _GROQ_OK


def _groq_post(path, body, content_type, timeout=300):
    """POST to Groq with UA + credential; backoff-retry on 429/5xx."""
    import urllib.request, urllib.error
    last = None
    for attempt in range(4):
        req = urllib.request.Request(
            f"https://api.groq.com/openai/v1/{path}", data=body,
            headers={"User-Agent": _GROQ_UA,
                     "Content-Type": content_type})
        _groq_auth(req)
        try:
            with _groq_opener().open(req, timeout=timeout) as r:
                sys.path.insert(
                    0, "/opt/muse/skills/custom-connector-setup/bin")
                from dynamic_credentials import read_json_response
                rl = {k.lower(): v for k, v in r.headers.items()
                      if k.lower().startswith("x-ratelimit")}
                if rl:
                    print(f"[groq] rate-limit headers: {rl}", flush=True)
                return read_json_response(r)
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode("utf-8", "replace")
            last = GroqError(f"Groq HTTP {e.code}: {detail}")
            if e.code == 429 or e.code >= 500:
                wait = float(e.headers.get("retry-after") or
                             (5 * (attempt + 1)))
                print(f"[groq] HTTP {e.code}, retry in {wait:.0f}s",
                      flush=True)
                time.sleep(min(wait, 60))
                continue
            raise last
        except Exception as e:  # network blip etc.
            last = GroqError(f"Groq request failed: {e}")
            time.sleep(5 * (attempt + 1))
    raise last


def _groq_transcribe_chunk(mp3_path, offset_s, audio=None):
    """One Groq call (audio must be < 25 MB) -> segment dicts."""
    import uuid
    boundary = uuid.uuid4().hex
    def field(name, value):
        return (f"--{boundary}\r\nContent-Disposition: form-data; "
                f"name=\"{name}\"\r\n\r\n{value}\r\n").encode()
    body = b"".join([
        field("model", GROQ_MODEL),
        field("language", "hi"),
        field("temperature", "0"),
        field("response_format", "verbose_json"),
        field("timestamp_granularities[]", "word"),
        field("timestamp_granularities[]", "segment"),
        field("prompt", PROMPT),
        (f"--{boundary}\r\nContent-Disposition: form-data; "
         f"name=\"file\"; filename=\"audio.mp3\"\r\n"
         f"Content-Type: audio/mpeg\r\n\r\n").encode(),
        Path(mp3_path).read_bytes(),
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    data = _groq_post("audio/transcriptions", body,
                      f"multipart/form-data; boundary={boundary}")
    words = [{"w": correct_word(romanize_word(w["word"].strip())),
              "s": round(offset_s + w["start"], 2),
              "e": round(offset_s + w["end"], 2)}
             for w in data.get("words", []) if w["word"].strip()]
    out = []
    for s in data.get("segments", []):
        a, b = offset_s + s["start"], offset_s + s["end"]
        ws = [w for w in words if a - 0.05 <= w["s"] < b + 0.05]
        if not ws:
            continue
        rms = 0.05
        if audio is not None:  # real loudness from the local 16k wav
            lo = int((a - offset_s) * 16000)
            hi = int((b - offset_s) * 16000)
            if hi > lo:
                rms = float((audio[lo:hi] ** 2).mean() ** 0.5)
        out.append({"start": round(a, 2), "end": round(b, 2),
                    "text": " ".join(w["w"] for w in ws),
                    "words": ws,
                    "logprob": round(s.get("avg_logprob", -0.2), 3),
                    "rms": round(rms, 4)})
    if not out and words:  # no segments returned: group words ourselves
        cur = []
        for w in words:
            cur.append(w)
            if w["w"].endswith((".", "?", "!")) or len(cur) >= 18:
                out.append({"start": cur[0]["s"], "end": cur[-1]["e"],
                            "text": " ".join(x["w"] for x in cur),
                            "words": cur, "logprob": -0.2, "rms": 0.05})
                cur = []
        if cur:
            out.append({"start": cur[0]["s"], "end": cur[-1]["e"],
                        "text": " ".join(x["w"] for x in cur),
                        "words": cur, "logprob": -0.2, "rms": 0.05})
    return out


def _extract_mp3(src, out, start_s=0.0, dur_s=0.0):
    """16 kHz mono 32 kbps mp3: ~0.24 MB/min, far under Groq's 25 MB cap."""
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(start_s),
           "-i", str(src)]
    if dur_s > 0:
        cmd += ["-t", str(dur_s)]
    cmd += ["-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", str(out)]
    subprocess.run(cmd, check=True)
    return out


def transcribe_groq(src, work, start_s, dur_s, tag="groq"):
    """Groq-transcribe [start_s, start_s+dur_s) of src, chunking long
    audio into <=10-minute pieces and merging timestamps."""
    work = Path(work)
    wav = work / f"{tag}_audio16k.wav"
    extract_wav(src, wav, start_s, dur_s)
    audio = _load_wav(wav)
    total = len(audio) / 16000.0
    out, chunk_s = [], 600.0
    off = 0.0
    while off < total:
        take = min(chunk_s, total - off)
        if take < 2:
            break
        mp3 = work / f"{tag}_{int(off)}.mp3"
        _extract_mp3(src, mp3, start_s + off, take)
        part = audio[int(off * 16000):int((off + take) * 16000)]
        out += _groq_transcribe_chunk(mp3, start_s + off, audio=part)
        print(f"[groq] {tag} {off:.0f}-{off + take:.0f}s done, "
              f"{len(out)} segments", flush=True)
        off += take
    return out


TURBO_REPO = "deepdml/faster-whisper-large-v3-turbo-ct2"


def caption_backend():
    """Which pass-2 backend will run: groq | turbo | medium | small."""
    if groq_available():
        return "groq"
    return caption_backend_local()


def caption_backend_local():
    """Best local pass-2 backend: turbo path | medium."""
    from huggingface_hub import snapshot_download
    try:
        p = snapshot_download(TURBO_REPO, local_files_only=True)
        if (Path(p) / "model.bin").exists() and \
                (Path(p) / "model.bin").stat().st_size > 500_000_000:
            return p  # local path = turbo
    except Exception:
        pass
    return "medium"


def transcribe_window(src, work, start_s, end_s, backend=None, tag="win"):
    """Pass 2: high-accuracy transcript of one clip window (source times)."""
    backend = backend or caption_backend()
    pad = 1.0
    a = max(start_s - pad, 0)
    wav = Path(work) / f"{tag}_{int(start_s)}_{int(end_s)}.wav"
    extract_wav(src, wav, a, (end_s - start_s) + 2 * pad)
    t0 = time.time()
    if backend == "groq":
        try:
            segs = transcribe_groq(src, work, a,
                                   (end_s - start_s) + 2 * pad, tag=tag)
            label = "groq-large-v3"
        except Exception as e:
            print(f"[asr] groq failed ({e}); falling back to local",
                  flush=True)
            backend = caption_backend_local()
            segs = None
        if segs is not None and is_loop(segs):
            print("[asr] groq loop detected; falling back to local",
                  flush=True)
            backend = caption_backend_local()
            segs = None
    else:
        segs = None
    if segs is None:
        label = "large-v3-turbo" if "/" in str(backend) else backend
        try:
            segs = _transcribe_local(_load_wav(wav), a, backend)
            if is_loop(segs):
                print("[asr] repetition loop detected, retrying with "
                      "anti-loop settings", flush=True)
                segs = _transcribe_local(_load_wav(wav), a, backend,
                                         retry=True)
        except Exception as e:
            print(f"[asr] {label} failed ({e}); falling back to small",
                  flush=True)
            label = "small-fallback"
            segs = _transcribe_local(_load_wav(wav), a, "small")
    print(f"[asr] window {start_s:.0f}-{end_s:.0f}s via {label}: "
          f"{len(segs)} segments in {time.time()-t0:.0f}s", flush=True)
    return segs, label


def transcribe_scan(src, work, start_s, scan_s, model_name="small"):
    """Pass 1: full-window scan for moment picking (cached).

    Groq large-v3 when reachable (clean transcript = better moment
    picking, seconds not minutes); local small model otherwise."""
    backend = "groq" if groq_available() else model_name
    # Cache key must identify the SOURCE, not just the window — otherwise
    # a different video with the same start/scan silently reuses the old
    # transcript (bit us 2026-12-28: Raj Shamani run picked Parul moments).
    sp = Path(src)
    fp = hashlib.md5(
        f"{sp.resolve()}|{sp.stat().st_size}|{int(sp.stat().st_mtime)}"
        .encode()).hexdigest()[:10]
    cache = Path(work) / (f"transcript_{fp}_{int(start_s)}_{int(scan_s)}"
                          f"_{backend}.json")
    if cache.exists() and (Path(work) / (cache.name + ".done")).exists():
        print(f"[asr] scan cached: {cache.name}", flush=True)
        return json.loads(cache.read_text())
    if backend == "groq":
        t0 = time.time()
        try:
            out = transcribe_groq(src, work, start_s, scan_s, tag="scan")
            if out and not is_loop(out):
                cache.write_text(json.dumps(out, ensure_ascii=False,
                                            indent=1))
                (Path(work) / (cache.name + ".done")).write_text("ok")
                print(f"[asr] groq scan: {len(out)} segments in "
                      f"{time.time()-t0:.0f}s", flush=True)
                return out
            print("[asr] groq scan empty/loop; local fallback",
                  flush=True)
        except Exception as e:
            print(f"[asr] groq scan failed ({e}); local fallback",
                  flush=True)
        cache = Path(work) / (f"transcript_{fp}_{int(start_s)}"
                               f"_{int(scan_s)}_{model_name}.json")
        if cache.exists() and (Path(work) / (cache.name + ".done")).exists():
            return json.loads(cache.read_text())
    wav = Path(work) / "audio16k.wav"
    extract_wav(src, wav, start_s, scan_s)
    audio = _load_wav(wav)
    out, chunk_s, t0 = [], 300, time.time()
    for off in range(0, int(len(audio) / 16000), chunk_s):
        part = audio[off * 16000:(off + chunk_s) * 16000]
        if len(part) < 16000 * 5:
            break
        out += _transcribe_local(part, start_s + off, model_name)
        print(f"[asr] scan minute {off//60}-{(off+chunk_s)//60} done, "
              f"{len(out)} segments, {time.time()-t0:.0f}s", flush=True)
        cache.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    cache.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    (Path(work) / (cache.name + ".done")).write_text("ok")
    return out
