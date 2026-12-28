"""RatnaCrest AI v2 — transcription layer.

Two-pass design (the product-smart way to spend compute):
  Pass 1 (scan):    small local model over the whole video -> moment picking.
  Pass 2 (caption): big model ONLY on the chosen clip windows (~3 min of
                    audio) -> clean captions where the viewer actually reads.

Pass 2 backends, in priority order:
  1. Groq whisper-large-v3 cloud  — if env GROQ_API_KEY is set.
     (Integration point only; no key ships with the demo. This is the one
     paid upgrade that unlocks full large-v3 accuracy + ~100x speed.)
  2. Local large-v3-turbo (CT2 int8) — best quality that fits this VM.
  3. Local medium -> small fallbacks.

All output words are Roman Hinglish, dictionary-corrected, word-timestamped.
"""
import json, os, re, subprocess, time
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
    """Clean one romanized word: fixups, then conservative vocab correction."""
    if not w or any(c.isdigit() for c in w):
        return w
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
    """Whisper repetition hallucination: same phrase over and over."""
    words = [w["w"].lower().strip(".,!?।") for s in segs for w in s["words"]]
    if len(words) < 20:
        return False
    return len(set(words)) / len(words) < 0.35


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


def _transcribe_groq(wav_path, offset_s):
    """Cloud path — only runs when GROQ_API_KEY is set by the owner."""
    import urllib.request, uuid
    key = os.environ["GROQ_API_KEY"]
    boundary = uuid.uuid4().hex
    body = b""
    def field(name, value):
        return (f"--{boundary}\r\nContent-Disposition: form-data; "
                f"name=\"{name}\"\r\n\r\n{value}\r\n").encode()
    body += field("model", "whisper-large-v3")
    body += field("language", "hi")
    body += field("response_format", "verbose_json")
    body += field("timestamp_granularities[]", "word")
    body += field("prompt", PROMPT)
    body += (f"--{boundary}\r\nContent-Disposition: form-data; "
             f"name=\"file\"; filename=\"audio.wav\"\r\n"
             f"Content-Type: audio/wav\r\n\r\n").encode()
    body += Path(wav_path).read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/audio/transcriptions", data=body,
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.loads(r.read())
    words = [{"w": correct_word(romanize_word(w["word"].strip())),
              "s": round(offset_s + w["start"], 2),
              "e": round(offset_s + w["end"], 2)}
             for w in data.get("words", []) if w["word"].strip()]
    # group words into ~sentence segments for downstream scoring/render
    segs, cur = [], []
    for w in words:
        cur.append(w)
        if w["w"].endswith((".", "?", "!")) or len(cur) >= 18:
            segs.append(cur); cur = []
    if cur:
        segs.append(cur)
    return [{"start": c[0]["s"], "end": c[-1]["e"],
             "text": " ".join(x["w"] for x in c), "words": c,
             "logprob": -0.2, "rms": 0.05} for c in segs]


TURBO_REPO = "deepdml/faster-whisper-large-v3-turbo-ct2"


def caption_backend():
    """Which pass-2 backend will run: groq | turbo | medium | small."""
    if os.environ.get("GROQ_API_KEY"):
        return "groq"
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
        segs = _transcribe_groq(wav, a)
        label = "groq-large-v3"
    else:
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
    """Pass 1: cheap full-window scan for moment picking (cached)."""
    cache = Path(work) / f"transcript_{int(start_s)}_{int(scan_s)}_{model_name}.json"
    if cache.exists() and (Path(work) / (cache.name + ".done")).exists():
        print(f"[asr] scan cached: {cache.name}", flush=True)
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
