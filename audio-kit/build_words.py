#!/usr/bin/env python3
"""Chooses the best take of every recorded word, trims it, slows it 15% and saves it for the app.

    python audio-kit/build_words.py <folder of raw takes> [--report file.json]

Each take is checked by a speech recogniser: it has to pick the right word out of the whole vocabulary,
and the clearest take that isn't rushed, dragged or followed by extra noise wins.
Writes native/assets/words/<word>.m4a and native/src/data/wordAudio.js. Needs ffmpeg (with rubberband), pocketsphinx.
"""
import json, os, re, subprocess, sys, tempfile
import numpy as np
import soundfile as sf
from pocketsphinx import Decoder
from record_words import slug

HERE = os.path.dirname(os.path.abspath(__file__)); NATIVE = os.path.join(HERE, "..", "native")
WB = {x["w"]: x for x in json.load(open(os.path.join(NATIVE, "src/data/wb.json"), encoding="utf-8"))["WORDS"]}
RATE, TEMPO, GAP = 24000, 0.85, 0.15
IPA = [("tʃ","CH"),("dʒ","JH"),("eɪ","EY"),("aɪ","AY"),("ɔɪ","OY"),("əʊ","OW"),("oʊ","OW"),("aʊ","AW"),("ɪə","IH R"),("eə","EH R"),("ʊə","UH R"),("juː","Y UW"),
       ("iː","IY"),("uː","UW"),("ɔː","AO"),("ɑː","AA"),("ɜː","ER"),("ə","AH"),("ɪ","IH"),("ʊ","UH"),("ʌ","AH"),("æ","AE"),("ɒ","AA"),("e","EH"),("ɛ","EH"),("i","IY"),("u","UW"),("ɔ","AO"),("ɑ","AA"),("a","AE"),
       ("ʃ","SH"),("ʒ","ZH"),("θ","TH"),("ð","DH"),("ŋ","NG"),("j","Y"),("ɡ","G"),("g","G"),("b","B"),("d","D"),("f","F"),("h","HH"),("k","K"),("l","L"),("m","M"),("n","N"),("p","P"),("r","R"),("ɹ","R"),("s","S"),("t","T"),("v","V"),("w","W"),("z","Z"),("x","K")]


def phones(ipa):
    out, s = [], re.sub(r"[/ˈˌ.\-\s()‿͡]", "", ipa.split(",")[0])
    while s:
        for a, b in IPA:
            if s.startswith(a): out.append(b); s = s[len(a):]; break
        else: s = s[1:]
    return " ".join(out)


DEC = Decoder(samprate=16000, loglevel="FATAL", lm=None)
KEY = {w: "w_" + slug(w) for w in WB}
for w, x in WB.items():                                  # each word as the app writes it (British/Australian), plus the recogniser's own (US) version
    p = phones(x["ipa"]); us = DEC.lookup_word(w)
    DEC.add_word(KEY[w], p, False)
    if us and us != p: DEC.add_word(KEY[w] + "(2)", us, False)
DEC.add_word("w_end", "AH", True)
DEC.add_jsgf_string("any", "#JSGF V1.0; grammar g; public <w> = " + " | ".join(KEY.values()) + ";")


def pcm16(a):
    n = int(len(a) * 16000 / RATE); pad = np.zeros(4800)
    a = np.interp(np.arange(n) * RATE / 16000, np.arange(len(a)), np.convolve(a, np.ones(3) / 3, "same"))
    return (np.clip(np.concatenate([pad, a / (np.abs(a).max() + 1e-9) * .7, pad]), -1, 1) * 32767).astype(np.int16).tobytes()


def run(raw):
    DEC.start_utt(); DEC.process_raw(raw, full_utt=True); DEC.end_utt(); return DEC.hyp()


def heard(a):
    DEC.activate_search("any"); h = run(pcm16(a)); return re.sub(r"\(\d\)", "", h.hypstr) if h else ""


SOUND = dict(IY="i", IH="u", EH="e", AE="a", AH="u", ER="u", UH="u", UW="w", OW="o", AO="0", AA="0", EY="E", AY="I", OY="O", AW="A", S="s", Z="s", SH="S", ZH="S", CH="C", JH="J",
             T="t", D="t", TH="f", DH="f", F="f", V="v", P="p", B="b", K="k", G="g", M="m", N="n", NG="n", L="l", W="W", Y="", HH="h", R="")
SWAPS = dict(G=["JH"], JH=["G"], K=["CH", "SH", "S"], CH=["K"], SH=["K"], S=["K"], AY=["IH", "IY"], EY=["AE", "AA"], AE=["EY", "AA"], IY=["EH", "AY"], EH=["IY"], IH=["AY"], OW=["AA"], AA=["OW", "AE"], UW=["AH"], HH=["JH"])
SPELT = dict(G="g", JH="g", K="c", CH="ch", SH="ch", S="c", HH="j")


def gist(ps):
    """a pronunciation with differences nobody would call wrong (weak vowels, r-colouring, voicing of s) removed"""
    o = "".join(SOUND.get(p, "") for p in ps); return re.sub(r"(.)\1+", r"\1", re.sub(r"u(?=[lnm])", "", o))


TESTS = [0]
def said(a, w):
    """"" if the word is said the way the app writes it, otherwise the wrong pronunciation it sounds more like"""
    ps = phones(WB[w]["ipa"]).split(); good, bad = {" ".join(ps)}, set()
    for i in range(1, 5):
        u = DEC.lookup_word(w if i == 1 else f"{w}({i})")
        if u: (good if gist(u.split()) == gist(ps) else bad).add(u)
    for i, p in enumerate(ps):
        for q in SWAPS.get(p, []):
            if p in SPELT and SPELT[p] not in w: continue
            v = ps[:i] + [q] + ps[i + 1:]
            if gist(v) != gist(ps): bad.add(" ".join(v))
    TESTS[0] += 1; keys = {f"v{TESTS[0]}x{j}": v for j, v in enumerate(sorted(good) + sorted(bad))}
    for j, (k, v) in enumerate(keys.items()): DEC.add_word(k, v, j == len(keys) - 1)
    DEC.add_jsgf_string("var", "#JSGF V1.0; grammar g; public <w> = " + " | ".join(keys) + ";"); DEC.activate_search("var")
    h = run(pcm16(a)); v = keys.get(h.hypstr) if h else None
    return "" if v in good else (v or "?")


def speech(a):
    """the spoken stretches of a take: [(start, end)] in samples, joined over gaps shorter than a stop consonant's"""
    f = int(.01 * RATE); e = np.array([np.sqrt(np.mean(a[i:i + f] ** 2)) for i in range(0, len(a) - f, f)]); on = e > max(.0025, e.max() * .012)
    out = []
    for i in np.where(on)[0]:
        if out and i - out[-1][1] <= 16: out[-1][1] = i + 1
        else: out.append([i, i + 1])
    return [(s * f, t * f) for s, t in out if t - s >= 4]


def candidates(folder, w):
    for n in sorted(os.listdir(folder)):
        if not n.endswith(".flac"): continue
        a, _ = sf.read(os.path.join(folder, n)); sp = speech(a)
        if not sp: continue
        if n.startswith("solo"):
            s, t = sp[0]; extra = len(sp) > 1
        else:                                             # the word after "...is": only usable if he paused before it
            if len(sp) < 2: continue
            s, t = sp[-1]; extra = False
        yield n[:-5], a, s, t, extra


def choose(folder, w):
    C = []
    for n, a, s, t, extra in candidates(folder, w):
        c = a[s:t]; C.append(dict(take=n, a=a, s=s, t=t, secs=(t - s) / RATE, extra=extra, ok=heard(c) == KEY[w], wrong=said(c, w)))
    if not C: return None, []
    med = np.median([c["secs"] for c in C])
    for c in C: c["rank"] = (-500 if c["wrong"] else 0) - 40 * abs(np.log(c["secs"] / med)) - (1000 if not c["ok"] else 0) - (15 if c["extra"] else 0)
    if not any(c["ok"] for c in C):                       # the recogniser doesn't know this one: trust the plain reading over a respelled one
        for c in C: c["rank"] -= 100 * c["take"].startswith("solo_r")
    C.sort(key=lambda c: -c["rank"]); return C[0], C


def finish(c, out):
    a = c["a"]; s = max(0, c["s"] - int(.03 * RATE)); t = min(len(a), c["t"] + int(.12 * RATE)); x = a[s:t].copy()
    n, z = int(.015 * RATE), int(.08 * RATE); x[:n] *= np.linspace(0, 1, n); x[-z:] *= np.linspace(1, 0, z)
    with tempfile.TemporaryDirectory() as d:
        sf.write(d + "/a.wav", x, RATE)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", d + "/a.wav", "-af", f"rubberband=tempo={TEMPO}:formant=preserved:transients=smooth:window=short", d + "/b.wav"], check=True)
        y, _ = sf.read(d + "/b.wav"); y = y * .1 / np.sqrt(np.mean(y[np.abs(y) > .005] ** 2)); y = y * min(1, .95 / np.abs(y).max())
        pad = np.zeros(int(GAP * RATE)); y = np.concatenate([pad, y, pad]); sf.write(d + "/c.wav", y, RATE)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", d + "/c.wav", "-ac", "1", "-c:a", "aac", "-b:a", "48k", "-movflags", "+faststart", out], check=True)
    return y


def main(argv):
    raw = argv[0]; rep = {}; dst = os.path.join(NATIVE, "assets", "words"); os.makedirs(dst, exist_ok=True)
    for w in WB:
        d = os.path.join(raw, slug(w))
        if not os.path.isdir(d): continue
        b, C = choose(d, w)
        rep[w] = dict(take=b and b["take"], ok=bool(b and b["ok"]), wrong=b and b["wrong"], secs=b and round(float(b["secs"]), 2), extra=b and b["extra"], good=sum(c["ok"] for c in C), of=len(C))
        # the slowed, finished clip has to be recognised too: take the best-ranked one that is
        out = os.path.join(dst, slug(w) + ".m4a")
        pick = next((c for c in C if c["ok"] and bool(c["wrong"]) <= bool(b["wrong"]) and heard(finish(c, out)) == KEY[w]), None)
        rep[w]["clear"] = bool(pick)
        if pick: rep[w]["take"] = pick["take"]
        elif b: finish(b, out)
    have = [w for w in WB if os.path.exists(os.path.join(dst, slug(w) + ".m4a"))]
    with open(os.path.join(NATIVE, "src/data/wordAudio.js"), "w", encoding="utf-8") as f:
        f.write("/* Built by audio-kit/build_words.py. word -> bundled recording */\nexport default {\n" + "".join(f'  {json.dumps(w)}: require("../../assets/words/{slug(w)}.m4a"),\n' for w in have) + "};\n")
    if "--report" in argv: json.dump(rep, open(argv[argv.index("--report") + 1], "w"), indent=0)
    print(len(rep), "words;", sum(not r["ok"] for r in rep.values()), "not recognised")
    return rep


if __name__ == "__main__":
    for w, r in main(sys.argv[1:]).items():
        if "-v" in sys.argv or not r["ok"] or r["extra"] or r["wrong"] or not r["clear"]: print(w, r)
