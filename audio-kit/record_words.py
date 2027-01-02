#!/usr/bin/env python3
"""Records every vocabulary word in the British male narrator (voices/male.wav) with Chatterbox Turbo.

Saves raw takes to audio-kit/out-words/<word>/: several of the word alone, and some of it ending a short
sentence, which often sounds more natural. The best take is chosen, trimmed and slowed afterwards.
Safe to stop and run again: finished words are skipped.

    python audio-kit/record_words.py              every word
    python audio-kit/record_words.py --limit 20   the next 20
    python audio-kit/record_words.py candid nuance
"""
import ctypes, json, os, re, sys, time
import numpy as np
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out-words")
RATE = 24000
# {w} = the word, {W} = capitalised
TAKES = [("solo1", "{W}."), ("solo2", "{W}."), ("solo3", "{W}."), ("line1", "The word is {w}."), ("line2", "Today's word is {w}.")]


def slug(w): return re.sub(r"[^a-z0-9]+", "_", w.lower()).strip("_")


def main(argv):
    limit = None
    if "--limit" in argv:
        i = argv.index("--limit"); limit = int(argv[i + 1]); del argv[i:i + 2]
    words = json.load(open(os.path.join(HERE, "words.json"), encoding="utf-8"))
    os.makedirs(OUT, exist_ok=True)
    # words the first pass got wrong: audio-kit/redo.json {word: [spellings that are read out correctly]}
    rp = os.path.join(HERE, "redo.json"); redo = json.load(open(rp, encoding="utf-8")) if os.path.exists(rp) else {}
    takes = lambda w: TAKES + [(f"solo_r{i}{k}", t) for i, t in enumerate(redo.get(w, [])) for k in range(4)]
    done = lambda w: all(os.path.exists(os.path.join(OUT, slug(w), n + ".flac")) for n, _ in takes(w))
    todo = argv or [w for w in words if not done(w)]
    if limit: todo = todo[:limit]
    if not todo: return print("Every word is already recorded.")
    if os.name == "nt": ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)   # keep the PC awake while recording
    import torch
    sys.path.insert(0, HERE)
    from chatterbox_gen import load_model
    model = load_model()
    model.prepare_conditionals(os.path.join(HERE, "voices", "male.wav"))
    print(f"{len(todo)} word(s) to record. You can close this window at any time and carry on later.", flush=True)
    t0 = time.time()
    for n, w in enumerate(todo, 1):
        d = os.path.join(OUT, slug(w)); os.makedirs(d, exist_ok=True)
        for k, (name, line) in enumerate(takes(w)):
            if os.path.exists(os.path.join(d, name + ".flac")): continue
            torch.manual_seed(1000 + k)
            with torch.inference_mode():
                a = model.generate(line.format(w=w, W=w[0].upper() + w[1:]), temperature=0.7).squeeze(0).cpu().numpy().astype(np.float32)
            tmp = os.path.join(d, name + ".tmp")
            sf.write(tmp, a[:RATE * 8], RATE, format="FLAC"); os.replace(tmp, os.path.join(d, name + ".flac"))
        left = (time.time() - t0) / n * (len(todo) - n) / 60
        print(f"[{n}/{len(todo)}] {w}   about {left:.0f} min left", flush=True)
    print("All words recorded.")


if __name__ == "__main__":
    main(sys.argv[1:])
