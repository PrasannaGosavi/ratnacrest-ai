"""Devanagari -> Roman Hinglish transliteration (practical, readable-first).

Whisper with language="hi" returns Devanagari. RatnaCrest house captions are
Roman Hinglish, so every word passes through here. English words pass through
untouched. Schwa deletion is approximate (final inherent 'a' dropped).
"""

VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o",
}
MATRAS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e",
}
CONS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "d", "ढ़": "dh", "फ़": "f",
}
SIGNS = {"ं": "n", "ँ": "n", "ः": "h", "़": "", "्": ""}
DIGITS = dict(zip("०१२३४५६७८९", "0123456789"))

# Common words where mechanical transliteration reads badly
FIXUPS = {
    "hai": "hai", "hain": "hain", "mein": "mein", "main": "main",
    "kyaa": "kya", "kyon": "kyun", "kyunki": "kyunki", "nahin": "nahi",
    "bhee": "bhi", "hee": "hi", "toh": "toh", "aur": "aur",
    "chahiye": "chahiye", "samajh": "samajh", "dekho": "dekho",
    "kaa": "ka", "kee": "ki", "yah": "yeh", "yahaan": "yahan",
    "vah": "woh", "galatee": "galti", "karate": "karte", "men": "mein",
    "yaheen": "yahin", "cheezen": "cheezein", "lekchar": "lecture",
    "samajhaa": "samjha", "hotaa": "hota", "hotee": "hoti",
    "karnaa": "karna", "denaa": "dena", "lenaa": "lena",
    "aapkaa": "aapka", "aapko": "aapko", "hamen": "hamein",
    "unhen": "unhein", "jisamen": "jismein", "isamen": "ismein",
    "usamen": "usmein", "kisamen": "kismein",
}


def romanize_word(word: str) -> str:
    if not any("\u0900" <= c <= "\u097f" for c in word):
        return word
    out, i, n = [], 0, len(word)
    while i < n:
        c = word[i]
        two = word[i:i + 2]
        if two in CONS:  # nukta consonants
            base, i = CONS[two], i + 2
        elif c in CONS:
            base, i = CONS[c], i + 1
        elif c in VOWELS:
            out.append(VOWELS[c]); i += 1; continue
        elif c in DIGITS:
            out.append(DIGITS[c]); i += 1; continue
        elif c in SIGNS:
            out.append(SIGNS[c]); i += 1; continue
        elif c in MATRAS:
            out.append(MATRAS[c]); i += 1; continue
        else:
            out.append(c); i += 1; continue
        # consonant: look ahead for matra / halant / inherent a
        if i < n and word[i] in MATRAS:
            out.append(base + MATRAS[word[i]]); i += 1
        elif i < n and word[i] == "्":
            out.append(base); i += 1
        elif i >= n:
            out.append(base)  # final schwa dropped
        else:
            out.append(base + "a")
    w = "".join(out)
    return FIXUPS.get(w.lower(), w)


def clean_word(w: str) -> str:
    """Tidy mechanical romanization: final long vowels read as short."""
    low = w.lower()
    if low in FIXUPS:
        return FIXUPS[low]
    for long, short in (("aa", "a"), ("ee", "i"), ("oo", "u")):
        if low.endswith(long) and len(low) > 3:
            return w[:-2] + short
    return w


def romanize_text(text: str) -> str:
    return " ".join(clean_word(romanize_word(w)) for w in text.split())
