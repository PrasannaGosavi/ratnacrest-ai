#!/usr/bin/env python3
"""Self-learning tests. Synthetic performance data lives ONLY here /
in a temp file — production weights stay neutral until real views."""
import json, tempfile
from pathlib import Path
import learning, asr

# L2 classifier
cases = {
    "3 galtiyan jo har student karta hai": "list",
    "ye secret koi nahi batata": "secret",
    "ye galti kabhi mat karna": "mistake",
    "200 kg deadlift bina belt ke": "number",
    "kyun fail hote hain log?": "question",
    "sabse bada dhokha ye hai": "shock",
    "ek student tha jo roz padhta tha": "story",
    "aaj hum baat karenge": "plain",
}
for text, want in cases.items():
    got = learning.classify_hook(text)
    assert got == want, f"{text!r}: {got} != {want}"
print("classifier OK", len(cases))

# L1 caption fixes through ASR layer
assert asr.correct_word("vijit") == "visit"
assert asr.correct_word("sitanbar") == "September"
assert "Hero Academy" in asr.correct_text(
    "ab heero akaadami kya karta tha")
assert "podcast" in asr.correct_text("ye podakaast hai")
print("caption fixes OK")

# L2 weights: synthetic only, Bayesian shrinkage sanity
rows = ([{"hook_type": "number", "views": 5000}] * 10
        + [{"hook_type": "plain", "views": 200}] * 10
        + [{"hook_type": "shock", "views": 100000}])  # 1 viral outlier
with tempfile.NamedTemporaryFile("w", suffix=".jsonl",
                                 delete=False) as f:
    for r in rows:
        f.write(json.dumps(r) + "\n")
    tmp = f.name
res = learning.update_weights(path=tmp)
w = res["weights"]
assert w["number"] > 1.0 > w["plain"], w
assert w["shock"] < 1.25, f"one viral clip swung weight: {w}"
assert learning.hook_weights()["number"] == 1.0  # prod untouched
print("weights synthetic OK", w)

# L3 styles + creator override
assert learning.style_profile("teacher")["zoom_punch_max"] == 1.04
assert learning.style_profile("finance")["keyword_pops_max"] == 6
assert learning.style_profile(creator="Team Aminder")["category"] \
    == "fitness"
print("styles OK")

# L1 preferences from seeded real feedback
p = learning.preferences()
assert 0.38 <= p["face_width_target"] <= 0.48, p
print("preferences OK", p["face_width_target"], p["samples"])
print("ALL LEARNING TESTS PASS")
