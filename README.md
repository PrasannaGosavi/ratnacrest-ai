# RatnaCrest AI v4 — Auto-Clipping Engine for Indian Creators

Ek long Hindi/Hinglish video do, ready-to-post vertical Shorts lo —
edited jaise human editor ne kiye hon. Engine khud moments choose karta hai.

## Web app (demo)

```bash
cd ~/workspace/ratnacrest-ai
~/workspace/.fwvenv/bin/python3 webapp.py        # http://localhost:8765
```

YouTube link paste karo ya video upload karo, clips/layout choose karo,
progress dekho, clips preview + download karo. Pricing section bhi hai
(demo — payment live nahi).

## CLI

```bash
~/workspace/.fwvenv/bin/python3 engine.py <video-file-ya-youtube-url> \
    --clips 4 --start-minute 8 --scan-minutes 15 --layout stack
```

Options: `--clips N`, `--scan-minutes`, `--start-minute`,
`--layout stack|centre|split|blur`, `--out DIR`, `--no-music`.
Output: `output-v3/clip1.mp4 …` (clip1 = best moment) (1080×1920) + `moments.json`.

## v3 fixes (PRASANNA feedback, 2026-12-28)

1. **Stretch bug khatm** — v2 stack layout 960x1080 half ko 1080x960
   scale karta tha (27% horizontal stretch, mote chehre). Ab har crop
   target aspect se banta hai, har scale `_scale()` guard se guzarta
   hai jo non-uniform scale pe error deta hai, setsar=1 har jagah.
   Regression test: `python3 qc.py --selftest` (circle har layout mein
   circle hi rehna chahiye).
2. **Raj Shamani podcast style** — tight face close-ups (face-detection
   crop), zoom punch + reframe cut har 2-3s, bade low-centre captions,
   number/keyword pops spoken word pe, bold hook headline upar.
3. **Moment brain** — hook-first scoring (bina hook wala opening
   reject), slow/filler/context-dependent opening penalty, clean
   caption transcript pe re-score, clip1 = sabse best moment.

## Andar kya hota hai (v2 base)

1. **Groq whisper-large-v3 ASR (v4)** — scan aur caption dono pass cloud
   pe: 15-min window ka scan ~30 second mein, har clip window 3–6 second
   mein. Key Muse ke Secure Vault se `custom.groq` connector surrogate
   ke through jaati hai (standalone use ke liye `GROQ_API_KEY` env bhi
   chalta hai). Groq down/rate-limited ho to engine khud local models
   (small scan, large-v3-turbo captions) pe fallback ho jata hai.
   Captions Roman Hinglish, dictionary correction ke saath.
2. **Moment selection** — hook (pehle 3.5s), numbers, strong claims,
   emotion, story arc, loudness peak, standalone-opening check
   (clip bina context ke samajh aana chahiye), complete ending.
3. **Editing layer** — silence/dead-air auto-cut (hard cuts), punch-in
   jump zooms (hook + emphasis lines pe tight), **shot-aware reframing**
   (face detection 1fps: 2 speakers = stack, 1 speaker = face pe centre,
   shot badle to layout badalta hai), fresh music bed har clip ke liye
   sidechain-ducked, loudness −14 LUFS.
4. **Captions** — house style: Poppins Bold, sentence case, dark pill,
   words gold hote jate hain, upar hook headline pehle ~3 second.

## Sach wali limitations

- Groq large-v3 ke baad bhi proper nouns aur bahut tez code-switching
  pe kabhi-kabhi ek-aadh shabd galat aata hai (dictionary fixups se
  common cases cover hain).
- Groq free tier: ~100 requests ke window mein rate limit (headers se
  pata chalta hai); ek full run ~9 requests leta hai.
- Render ab bhi is VM (1.5 CPU) pe slow hai: ~2–5 min per clip.
  Bechne ke liye render bhi cloud/GPU pe le jaana hoga.
- Moment scoring heuristic hai, LLM nahi — hook signals pakadta hai,
  viral guarantee nahi.
- Face detection YuNet se hai; side-profile/dark shots pe layout hint
  pe fallback hota hai.

## Agla step (bechne ke liye)

1. Per-user job queue + cloud render (ASR cloud ho gaya hai, v4)
2. LLM moment ranking + hook writing
3. Payments (Razorpay) + accounts — pricing page taiyaar hai
4. Auto-post to YouTube/Instagram + performance feedback loop

## Pro sample style (2027-01-02, PRASANNA approved)

Chris Hitchko declined a US sample as "just close-up + captions" —
paid samples must visibly show the editing. Future seeding/sample
batches use `pro_sample=True` (`edit.PRO_SAMPLE`, CLI `--pro-sample`):

1. **Hook text banner** first 3.0s, Anton 92, gold keyword, dark pill.
2. **Punch-in zoom** every ~2.4s alternating tight/wide (1.10 open,
   1.16 emphasis/number beats, 1.08 mid, 1.0 wide), zoom around the
   face, face-width capped — speaker stays centred, never cut.
   Centre pieces use the `pro` layout: speaker upper 1080x1500 zone
   at decent medium close-up, blurred extension below for
   captions/cards (full 9:16 crop of landscape = huge face, no punch
   room). Stack zoom capped 1.08.
3. **Visual/stat cards** (`edit.add_visual_cards`) timed to the spoken
   words they illustrate — explicit `visual_cards=[{match,label,sub}]`
   from what is actually said, or auto number/strong-word cards.
   No random stock/B-roll mismatch. Cards at y~1260, clear of chin,
   hook and captions. No SFX, no watermark, fresh music bed,
   captions house style, uniform scaling only.
4. **Burned-in source captions**: pass `source_caption_band`
   (CLI `--source-caption-band 0.21`) = bottom fraction of source to
   exclude from every crop. Double-caption clip = hold, never send.

Proof: Nathan Latka held clip remade 2027-01-02
(`seeding-us2/remake_nathan_pro.py`, final-pro/) — double captions
gone, +68% / $4.5M / COVID / Productivity tooling / SEO cards.
Show PRASANNA first; email only on his count.
