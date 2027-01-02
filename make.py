import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import accumulate
from pathlib import Path

from dotenv import load_dotenv

os.chdir(Path(__file__).parent)
load_dotenv() or load_dotenv(".env.example")
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import clean
import footage
import fx
import hf
import kaggle_gpu
import meta
import motion
import qa
import render
import sound
import visuals
import voice
import writer

for key, value in visuals.STYLES.get(os.getenv("STYLE", ""), ("", "", {}))[2].items():
    os.environ[key] = value
OUT = Path("output")
# in the cloud nobody watches the log: a card, an effect or a picture that cannot be made stops the stage with its
# reason (the worker runs it once more, then reports), instead of a film quietly made without it
STRICT = os.getenv("STRICT") == "1"
PLAN_ONLY = lambda: os.getenv("PLAN_ONLY") == "1"  # plan_gate: shots and sound worked out, nothing drawn


def folder_for(topic):
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:60]
    return OUT / (slug or hashlib.md5(topic.encode()).hexdigest()[:10])


def script(topic, minutes):
    folder = folder_for(topic)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "topic.txt").write_text(topic, encoding="utf-8")
    if not (folder / "script.md").exists():
        print(f"script: {topic}")
        writer.write_script(topic, folder, minutes)
    print(f"script ready: {folder / 'script.md'}")
    return folder


def card_spec(e, folder, pics):
    """Write a full screen card spec next to the pictures. A document card first finds a public domain picture on
    Wikimedia Commons; without one it becomes a caption. Returns (path or caption, credit)."""
    e = dict(e)
    if e["kind"] == "document":
        words = str(e.get("query", "")).split()
        dst = folder / f"doc{hashlib.md5(str(e.get('query')).encode()).hexdigest()[:8]}.jpg"
        # the file name must carry most of the query's words, so "Joseph Moore" never brings back another Joseph Moore
        key = [w.lower() for w in words if len(w) > 3]
        fits = lambda r: sum(w in r[1].lower() for w in key) >= max(1, round(len(key) * 0.6))
        try:
            found = next((r for r in visuals.commons(" ".join(words), 8) if fits(r)), None)
            if found and not dst.exists():
                visuals.download(found[0], dst)
        except Exception:
            found = None
        if not dst.exists():
            return {**e, "kind": "caption"}, None
        e["image"] = str(dst)
    if e["kind"] == "card":  # a HyperFrames card: its frames are drawn now, on this thread (the browser is not shared)
        slots = {k: v for k, v in (e.get("slots") or {}).items() if k not in hf.image_slots(e["card"])}
        slots.update({k: str(pics[n % len(pics)]) for n, k in enumerate(hf.image_slots(e["card"]))} if pics else {})
        out = folder / "hf" / hashlib.md5(json.dumps([e["card"], slots], sort_keys=True).encode()).hexdigest()[:10]
        try:
            card_frames(e["card"], slots, out)
        except Exception as err:  # on the Mac the words still show as a caption; in the cloud the build stops
            print(f"  card {e['card']} skipped ({str(err)[:60]})")
            return {"kind": "caption", "title": writer.headline(e)}, None
        e = {"kind": "hf", "card": e["card"], "frames": str(out)}
    if e["kind"] == "list":
        e["images"] = [str(p) for p in pics[:len(e.get("items", []))]]
    path = folder / f"card_{hashlib.md5(json.dumps(e, sort_keys=True).encode()).hexdigest()[:8]}.json"
    folder.mkdir(parents=True, exist_ok=True)  # the plan gate plans a chapter before any of its pictures is drawn
    path.write_text(json.dumps(e, ensure_ascii=False), encoding="utf-8")
    return path, found[1] if e["kind"] == "document" else None


CARDS = ("number", "list", "bars", "map", "document", "timeline", "compare", "quote", "stamp", "calendar", "card")
# the film is the story told in pictures: every beat its own drawn scene, no proof cards, article pages, maps or stock
# clips cut in (the owner's choice, 22 Dec). PICTURES_ONLY=0 brings them back
PICTURES_ONLY = lambda: os.getenv("PICTURES_ONLY", "1") == "1"
HF_SECONDS = 3.0  # a card's entrance is drawn; after it the last frame holds under a slow push
OVERLAYS = ("caption", "title", "headline", "hfo")
# sounds of a card: (seconds after the card starts, effect); the stamp lands at 0.9 s, the marker circles at 0.7 s
CARD_SOUND = {"number": [(0, "whoosh"), (0.1, "hit")], "map": [(0, "whoosh")], "list": [(0, "whoosh")],
              "bars": [(0, "whoosh"), (0.4, "tick")], "document": [(0, "paper")], "timeline": [(0, "whoosh")],
              "compare": [(0, "whoosh")], "quote": [(0, "paper")], "stamp": [(0, "paper"), (0.9, "hit")],
              "calendar": [(0, "whoosh"), (0.1, "paper"), (0.7, "tick")], "hf": [(0, "paper"), (0.35, "pop")]}


def cut_in(shots, t, card, hold):
    """A full screen card from exactly t to t + hold. The shots it covers are trimmed; a piece left shorter than
    1 s goes to its neighbour so there is no flash cut."""
    head, tail, pos = [], [], 0.0
    for s in shots:
        a, b = pos, pos + s[1]
        pos = b
        if b <= t + 1e-6:
            head.append(s)
        elif a >= t + hold - 1e-6:
            tail.append(s)
        else:
            if a < t:
                head.append([s[0], t - a, s[2], *s[3:]])
            if b > t + hold:
                extra = [{k: v for k, v in s[3].items() if k not in ("intro", "caption")}] if len(s) > 3 else []
                tail.append([s[0], b - t - hold, s[2] + t + hold - a, *extra])
    if head and head[-1][1] < 1.0:  # too short to read: the shot before takes it, or the card starts with the chapter
        short = head.pop()
        if head:
            head[-1][1] += short[1]
        else:
            hold, t = hold + short[1], t - short[1]
    if tail and tail[0][1] < 1.0:
        short = tail.pop(0)[1]
        if tail:
            tail[0][1] += short
        else:
            hold += short
    return head + [[card, hold, 0.0, {"card_t": t}]] + tail


_labels = {"n": 0}


def card_frames(card, slots, out):
    """A HyperFrames card's frames, tried twice: a busy machine can miss one browser start."""
    if PLAN_ONLY():
        return out
    try:
        return hf.render(card, slots, HF_SECONDS, out)
    except Exception:
        try:
            return hf.render(card, slots, HF_SECONDS, out)
        except Exception as err:
            if STRICT:
                raise SystemExit(f"card {card} could not be drawn: {str(err)[:200]}")
            raise


def tier2(e, folder):
    """Every second caption becomes a HyperFrames tier2 card, so the lower third is not the same box all video: a
    name gets a lower third (tag, name, role), anything else a label (term, detail). Variants go in turn."""
    _labels["n"] += 1
    if _labels["n"] % 2 or os.getenv("HF_LABELS", "1") != "1":
        return e
    title, sub = str(e.get("title", "")), str(e.get("sub", ""))
    is_name = re.fullmatch(r"(?:[A-Z][a-z]+\.? ){1,3}[A-Z][a-z]+", title.strip()) and not re.search(r"\d", title)
    pool = hf.LOWER if is_name else hf.LABELS
    if not pool:  # the kit is not in assets/hyperframes
        return e
    card = pool[(_labels["n"] // 2) % len(pool)]
    slots = {"tag": "", "name": title, "role": sub} if is_name else {"term": title, "detail": sub}
    out = folder / "hf" / hashlib.md5(json.dumps([card, slots]).encode()).hexdigest()[:10]
    try:
        card_frames(card, slots, out)
    except Exception as err:  # on the Mac the plain caption still works; in the cloud the build stops
        print(f"  card {card} skipped ({str(err)[:60]})")
        return e
    return {**e, "kind": "hfo", "card": card, "frames": str(out)}


MONTHS = r"January|February|March|April|May|June|July|August|September|October|November|December"
FX_SOUND = {"typewriter": [(0.25, "tick")], "number": [(0.25, "pop")], "marker": [(0.15, "pop"), (0.8, "paper")],
            "slam": [(0.2, "whoosh"), (0.45, "hit")]}
_kinetic = {"n": 0}


def kinetic(e, folder, want=None, seconds=None):
    """A caption as a HyperFrames kinetic caption (fx.py): a date types itself out, a number pops in digit by digit,
    a big line slams in, and every other plain caption gets a marker circle on its key word. Names stay lower thirds.
    want: the director's choice (typewriter, number, slam, marker or plain); it wins when the caption can carry it.
    Returns the caption with its frames, or None to keep the caption as it was."""
    if os.getenv("FX_CAPTIONS", "1") != "1":
        return None
    title, sub = str(e.get("title", "")).strip(), str(e.get("sub", "")).strip()
    if not title or len(title) > 48:
        return None
    num = re.fullmatch(r"(?:about |over |nearly )?([$£]?[\d][\d,.]*)\s*(%|[A-Za-z]+)?(?: .*)?", title, re.I)
    if want == "plain" and e.get("kind") != "title":
        return None
    if want == "slam" and e.get("kind") != "title":
        kind, values = "slam", {"text": title}
    elif want == "typewriter":
        kind, values = "typewriter", {"text": title.upper()}
    elif want == "number" and num:
        kind, values = "number", {"value": num.group(1), "unit": num.group(2) or "", "sub": sub}
    elif want == "marker" and e.get("kind") != "title":
        words = re.findall(r"[A-Za-z']+", title)
        said = str(e.get("word", "")).strip(".,;:!?")
        word = said if said.lower() in title.lower() and len(said) > 3 else max(words, key=len, default="")
        kind, values = "marker", {"text": title, "word": word}
    elif e.get("kind") == "title":
        kind, values = "slam", {"text": title}
    elif re.search(rf"\b1\d{{3}}\b|\b({MONTHS})\b", title):
        kind, values = "typewriter", {"text": title.upper()}
    elif num and not re.search(r"\b1\d{3}\b", title):
        kind, values = "number", {"value": num.group(1), "unit": num.group(2) or "", "sub": sub}
    elif re.fullmatch(r"(?:[A-Z][a-z]+\.? ){1,3}[A-Z][a-z]+", title):
        return None  # a name: the lower third says it better
    else:
        _kinetic["n"] += 1
        if _kinetic["n"] % 2:
            return None
        words = re.findall(r"[A-Za-z']+", title)
        said = str(e.get("word", "")).strip(".,;:!?")
        word = said if said.lower() in title.lower() and len(said) > 3 else max(words, key=len, default="")
        kind, values = "marker", {"text": title, "word": word}
    if seconds:  # a caption held over several shots: its exit comes when it leaves the screen
        values["seconds"] = round(seconds, 1)
    out = folder / "fx" / f"{kind}_{fx.key(kind, values)}"
    got = fx.frames(kind, values, out)
    return {**e, "kind": "hfo", "fx": kind, "card": f"hyperframes {kind}", "frames": str(got), "step": 1} if got else None


CAPTION_HOLD = float(os.getenv("CAPTION_HOLD", "8"))  # seconds a caption may stay on after its word
SAME_MAX = 7.5  # seconds one picture may stay on in a row (qa: longest same picture, at most 8)
TAKE_MAX = 7.9  # how long a neighbour's run may grow when it takes a shot of a run too long (day 7: 8.06 s left)


def put_caption(shots, t, e):
    """A caption or title on the picture shot that is showing at t, appearing on the word. If the shot ends within
    1.8 s, the cut moves a little later so the caption can be read; "_t" keeps the word time for later."""
    pos = 0.0
    for j, s in enumerate(shots):
        if pos + s[1] > t:
            break
        pos += s[1]
    else:
        return None
    if s[0].suffix == ".json":  # the word falls on a card: the caption waits for the picture after it
        pos += s[1]
        j, s = j + 1, shots[j + 1] if j + 1 < len(shots) else None
        if not s or pos - t > 2.5:
            return None
    if len(s) < 4 or s[0].suffix == ".json" or "caption" in s[3]:
        return None
    short = 1.8 - (pos + s[1] - max(t, pos))
    nxt = shots[j + 1] if j + 1 < len(shots) else None
    if short > 0 and nxt and nxt[0].suffix != ".json" and nxt[1] - short >= 1.2:
        s[1] += short
        nxt[1] -= short
    s[3]["caption"] = {**e, "_t": t}
    return s[3]["caption"]


def break_long_runs(shots):
    """A beat that is spoken slowly keeps its one picture on for longer than SAME_MAX (day 6: one shot of 9 s): the last shot of
    such a run shows the next beat's picture a little early, or its first shot the beat before's a little longer,
    whichever stays within SAME_MAX itself. A run neither can take stays as it is."""
    pic = lambda s: s[0].suffix.lower() in (".jpg", ".png") and len(s) > 3
    for i in range(len(shots) - 1, -1, -1):  # one shot that long (a slow beat): two halves, so one can borrow
        s = shots[i]
        if pic(s) and s[1] > SAME_MAX:
            s[1] /= 2
            second = [s[0], s[1], s[2], {k: v for k, v in s[3].items() if k not in ("caption", "intro")}]
            cap = s[3].get("caption")
            if cap and cap["_t"] >= sum(x[1] for x in shots[:i]) + s[1]:  # its word is in the second half
                second[3]["caption"] = s[3].pop("caption")
            shots.insert(i + 1, second)
    runs = []  # [first, last, seconds] of one picture in a row
    for i, s in enumerate(shots):
        if runs and pic(s) and pic(shots[i - 1]) and qa.root(s[0]) == qa.root(shots[i - 1][0]):
            runs[-1][1:] = [i, runs[-1][2] + s[1]]
        else:
            runs.append([i, i, s[1]])
    for k in range(len(runs) - 1, -1, -1):  # from the end, so a shot cut in two moves no run still to come
        first, last, secs = runs[k]
        if secs <= SAME_MAX or first == last or not pic(shots[first]):
            continue
        after, before = (runs[k + 1] if k + 1 < len(runs) else None), (runs[k - 1] if k else None)
        if after and pic(shots[after[0]]) and after[2] + shots[last][1] <= TAKE_MAX:
            shots[last][0] = shots[after[0]][0]
            after[2] += shots[last][1]
        elif before and pic(shots[before[1]]) and before[2] + shots[first][1] <= TAKE_MAX:
            shots[first][0] = shots[before[1]][0]
            before[2] += shots[first][1]
        else:
            # neither can take a whole shot: only the seconds too many go, to the next picture from the end of the run
            # and, where it has no room for them all, the rest to the picture before from its start (day 11: 6.25 s,
            # 8.74 s and 6.83 s in a row, held at 8.74 because only the next picture was asked)
            extra = secs - SAME_MAX
            room = lambda r, end: max(0.0, TAKE_MAX - r[2]) if r and pic(shots[r[end]]) else 0.0
            ra, rb, least = room(after, 0), room(before, 1), max(extra, 0.5)  # no sliver of a picture under 0.5 s
            # the first way that leaves every shot of the run a second at least (day 13: the next picture had room,
            # but its 3.16 s shot would keep 0.91 s, so the run stayed 9.75 s though the picture before had room too)
            ways = [(least, 0.0) if ra >= least else None, (0.0, least) if rb >= least else None,
                    (min(ra, extra - 0.5), extra - min(ra, extra - 0.5)) if ra >= 0.5 and rb >= 0.5 and ra + rb >= extra
                    else None]
            take_a, take_b = next((w for w in ways if w and shots[last][1] - w[0] >= 1.0 and shots[first][1] - w[1] >= 1.0),
                                  (0.0, 0.0))
            if not take_a and not take_b:
                cutaway(shots, first, last, before if before and pic(shots[before[1]]) else after)
                continue
            if take_a:
                shots[last][1] -= take_a
                shots.insert(last + 1, [shots[after[0]][0], take_a, shots[last][2],
                                        {x: v for x, v in shots[last][3].items() if x not in ("caption", "intro")}])
                after[2] += take_a
            if take_b:
                start = sum(x[1] for x in shots[:first])
                piece = [shots[before[1]][0], take_b, shots[first][2],
                         {x: v for x, v in shots[first][3].items() if x not in ("caption", "intro")}]
                cap = shots[first][3].get("caption")
                if cap and cap.get("_t", start + take_b) < start + take_b:  # its word is now under the borrowed piece
                    piece[3]["caption"] = shots[first][3].pop("caption")
                shots[first][1] -= take_b
                shots.insert(first, piece)
                before[2] += take_b
    return shots


def cutaway(shots, first, last, other):
    """A run too long with no neighbour that can take its extra seconds (day 18: a card on one side, a 7.17 s
    picture on the other) cuts away to that neighbour's picture for a second in its middle, so it is two runs.
    No picture more is drawn."""
    if not other or first == last or shots[other[0]][0].suffix.lower() not in (".jpg", ".png"):
        return
    half = sum(s[1] for s in shots[first:last + 1]) / 2
    at, pos = first + 1, shots[first][1]
    while at < last and pos + shots[at][1] <= half:
        pos, at = pos + shots[at][1], at + 1
    donor = at if shots[at][1] >= shots[at - 1][1] else at - 1  # the longer shot beside the cut gives the second
    if shots[donor][1] < 2.0:
        return
    shots[donor][1] -= 1.0
    shots.insert(at, [shots[other[0]][0], 1.0, shots[at][2],
                      {x: v for x, v in shots[at][3].items() if x not in ("caption", "intro")} if len(shots[at]) > 3 else {}])


def hold_captions(shots, stop):
    """Every caption stays on over the next picture shots (until stop(word time), CAPTION_HOLD at most), going on
    from where it was: no second entrance, its exit at the end of the last shot. On its one shot of 3.7 s a caption
    was on screen a third of the time although half the sentences had one (day 6, held at 33.8%, target 45).
    Run once every element is placed and the cuts are final. Returns {id of the caption: [it and its copies]}."""
    held, pos = {}, 0.0
    for i, s in enumerate(shots):
        pos += s[1]
        c = s[3].get("caption") if len(s) > 3 else None
        if not c or c.get("kind") != "caption" or c.get("held"):
            continue
        t, end, out = c["_t"], min(stop(c["_t"]), c["_t"] + CAPTION_HOLD), [c]
        at = pos
        for nxt in shots[i + 1:]:
            if at >= end - 1.0 or at + nxt[1] > end + 1.5 or len(nxt) < 4 or nxt[0].suffix == ".json" or "caption" in nxt[3]:
                break
            nxt[3]["caption"] = {**c, "held": True, "from": round(at - t, 3)}
            out.append(nxt[3]["caption"])
            at += nxt[1]
        if len(out) > 1:
            for x in out:
                x["dur"] = round(at - t, 3)
        held[id(c)] = out
    return held


def lit(ch, plan):
    """The picture prompts of a chapter, each with the light of its sentence's mood."""
    prompts = [p if os.getenv("AI_IMAGES", "1") == "1" else None for p, *_ in ch["shots"]]
    moods, word = sorted((plan or {}).get("moods", [])), 0
    for i, (_, n, *_) in enumerate(ch["shots"]):
        mood = next((m for w, m in reversed(moods) if w <= word), None)
        if prompts[i] and mood in visuals.MOOD_LIGHT and not prompts[i].lower().startswith("source:"):
            prompts[i] = f"{prompts[i]}, {visuals.MOOD_LIGHT[mood]}"
        word += n
    return prompts


# a picture stays on screen for about this many spoken words (188 a minute: about 6 seconds); a longer beat gets a
# second and third view of its scene. One picture per 40 word beat held 13 seconds and drifted off the sentence.
WORDS_PER_PICTURE = int(os.getenv("WORDS_PER_PICTURE", "22"))  # 18 gave day 6 12.4 pictures a minute (at most 12)
VIEWS = ("the same moment from another angle, closer", "the same scene from further away, wide",
         "a detail of the same moment up close: hands, faces, weapons")
PER_MINUTE = 11.5  # pictures a chapter may draw a minute (qa: different pictures per minute, at most 12)


def pace():
    """(words a picture stays for, pictures a minute). A film told in pictures draws one picture for each scene,
    made from that scene's own words, so the voice and the picture say the same thing; a scene spoken longer than
    SAME_MAX gets another angle of the same moment, never a picture of something else."""
    if PICTURES_ONLY():
        return 1000, 14.0
    return WORDS_PER_PICTURE, PER_MINUTE
UNREAD_MAX = 0.1  # share of pictures the vision API may leave unanswered before the check waits for it
REDRAW_FLOOR = 0.4  # under this share fit at the first look, a redraw cannot save the film (good films: 62% and up)
SOURCE_MAX = float(os.getenv("SOURCE_MAX", "4.5"))  # an article fills the screen this long, then the beat's picture


def source_parts(line):
    """'source: <screenshot> | <outlet> | <date> | <picture prompt>' as (screenshot, outlet, date, prompt)."""
    return tuple(([x.strip() for x in line[7:].split("|")] + ["", "", ""])[:4])


def beat_lengths(ch, dur, words):
    """Seconds each narration beat is spoken, from the voice's word times."""
    times = [w[0] for w in words] or [0.0]
    cum, starts = 0, []
    for _, n, *_ in ch["shots"]:
        starts.append(times[min(cum, len(times) - 1)] if starts else 0.0)
        cum += n
    return [round(b - a, 2) for a, b in zip(starts, starts[1:] + [dur])]


def pictures_of(ch, plan, skip=()):
    """Every picture a chapter draws, in order: (prompt, beat, pose steps). A clip line is drawn like a picture line
    when it gets no real footage (in the cloud always: the render machine has no GPU); a beat that shows an article
    draws its own picture for the time after the article."""
    clips = os.getenv("CLIPS", "1") == "1" and os.getenv("CLOUD") != "1" and not PICTURES_ONLY()
    beats, lengths = [], ch.get("lengths")
    words, per_minute = pace()
    for i, (p, shot) in enumerate(zip(lit(ch, plan), ch["shots"])):
        if not p or i in skip:
            continue
        if p.lower().startswith("clip:"):
            if clips:
                continue
            p = f"{p[5:].strip()}, showing: {shot[2][:150]}"
        if p.lower().startswith("source:"):
            p = source_parts(p)[3]
            if not p:
                continue
        need = min(3, math.ceil(lengths[i] / SAME_MAX)) if lengths else 1  # a slowly spoken beat: one every SAME_MAX
        beats.append([p, i, shot, need, max(1, min(len(VIEWS) + 1, max(need, -(-shot[1] // words))))])
    if lengths:  # the views a long sentence adds come off the quickest beats first (day 13: 12.01 pictures a minute)
        budget = int(per_minute * sum(lengths) / 60)
        while sum(b[4] for b in beats) > budget:
            spare = [b for b in beats if b[4] > b[3]]
            if not spare:
                break
            min(spare, key=lambda b: lengths[b[1]] / b[4])[4] -= 1
    poses = lambda shot: shot[3] if os.getenv("POSES", "1") == "1" else []
    return [(p if v == 0 else f"{p}, {VIEWS[v - 1]}", i, poses(shot) if v == 0 else [])
            for p, i, shot, _, views in beats for v in range(views)]


def spoken(s, voices):
    """How long each beat is spoken, on every chapter, for pictures_of: the GPU stage, the plan gate and every
    chapter machine then plan the same pictures."""
    for ch, (_, dur, words) in zip(s["chapters"], voices):
        ch["lengths"] = beat_lengths(ch, dur, words)


def thumb_pictures(folder):
    """The pictures the thumbnail's design asks for ({"main"} or {"left", "right"}), drawn with the film's, and the ones
    still to draw. Nothing when research/thumbnail.json has no design: the thumbnail then uses the film's cover."""
    f = folder / "research" / "thumbnail.json"
    spec = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    keys = {"left": "left_picture", "right": "right_picture"} if spec.get("design") == "versus" else {"main": "picture"}
    keys = {k: spec[v] for k, v in keys.items() if spec.get("design") and spec.get(v)}
    if not keys:
        return {}, []
    paths, todo, _ = visuals.pending([visuals.thumb_prompt(p, spec["design"]) for p in keys.values()], folder / "img" / "thumb")
    return dict(zip(keys, paths)), todo


def on_kaggle(s, plans, folder):
    """Every picture of the video drawn in one Kaggle run while the Mac speaks; the chapters later find them done.
    A clip line may become real footage, so it stays with the Mac."""
    if os.getenv("AI_IMAGES", "1") != "1":
        return 0
    if not kaggle_gpu.ready():  # the GPU stage on the Mac (cloud.py gpu): the chapters draw theirs, the thumbnail's here
        thumbs = thumb_pictures(folder)[1]
        if thumbs and os.getenv("CLOUD") == "1" and visuals.engine() == "local":
            visuals.local(thumbs, [])
        return 0
    todo, moves = [], []
    for i, (ch, plan) in enumerate(zip(s["chapters"], plans)):
        flat = pictures_of(ch, plan)
        _, t, m = visuals.pending([f[0] for f in flat], folder / "img" / f"{i:02d}", [f[2] for f in flat])
        todo, moves = todo + t, moves + m
    todo += thumb_pictures(folder)[1]
    try:
        return kaggle_gpu.pictures(todo, moves)
    except (Exception, SystemExit) as err:  # Kaggle down or the account not set up: the Mac draws them as before
        if STRICT:
            raise
        print(f"  kaggle: skipped ({str(err)[:120]}), pictures stay on the Mac")
        return 0


# Only faults a viewer would notice count. The first check asked "does it fit" against the whole picture prompt and
# failed half the pictures for a sunny sky where the prompt said stormy, two archers instead of one, or a flashback
# to Uhud in a film about Qadisiyyah; the real faults (folding chairs, a cannon, writing on a Sasanian arch) were
# hidden among them. Each fault has its own field and the verdict is made here, not by the model.
# Four yes or no questions, each about what is in the picture, and a separate field for what was seen. The field
# by field version ("later: anything that did not exist...: firearms, cannons, ...") was answered by Qwen2.5-VL-3B
# with the examples themselves on 90 of 114 pictures: a small model fills a field with the words next to it.
FIT = """A documentary about {subject}. This picture is on screen while the narrator says:
"{line}"
It was drawn from: "{prompt}"
Answer four questions about what you can actually see in the picture:
1. later: is there an object that did not exist in that time and place?
2. writing: is there readable writing, letters or numbers?
3. body: is a person or an animal clearly deformed?
4. unrelated: does the picture show something else than what the narrator says?
Most pictures have none of these. Light, weather, colours and missing details of the prompt do not count.
Answer with JSON only: {{"later": false, "writing": false, "body": false, "unrelated": false, "what": ""}}
Set a question to true only when you see it, and then name what you see in "what"."""
FAULTS = ("later", "writing", "body", "unrelated")
# several pictures in one call: the free calls a day are what runs out, not the tokens (AI Studio, 24 Nov: 505 of 500
# calls but 92K of 250K tokens a minute), and one picture a call spent about 400 calls on a film
FIT_MANY = """A documentary about {subject}. Below are {n} pictures, each after the line the narrator says while it is
on screen and the prompt it was drawn from. For each picture answer four questions about what you can actually see:
1. later: is there an object that did not exist in that time and place?
2. writing: is there readable writing, letters or numbers?
3. body: is a person or an animal clearly deformed?
4. unrelated: does the picture show something else than what its narrator line says?
Most pictures have none of these. Light, weather, colours and missing details of the prompt do not count.
Set a question to true only when you see it in that picture, and then name what you see in "what".
Answer with JSON only, one item per picture in order:
{{"pictures": [{{"n": 1, "later": false, "writing": false, "body": false, "unrelated": false, "what": ""}}]}}"""
PICTURE_BATCH = int(os.getenv("PICTURE_BATCH", "5"))


def parse(answer):
    """A model's answer as a dict, or None when it is not readable JSON (a trailing comma once stopped the GPU
    stage twice): such a picture counts as not answered and goes to the next judge."""
    if isinstance(answer, dict):
        return answer
    try:
        got = writer.objects(answer)
    except (ValueError, TypeError):
        return None
    return got if isinstance(got, dict) and any(k in got for k in FAULTS) else None


def faults(answer):
    """The faults in a model's answer (FIT): empty when the picture fits. A question answered true carries "what";
    an older answer with the fault named in its field still counts."""
    got = parse(answer) or {}
    said = lambda v: v is True or (isinstance(v, str) and v.strip().lower() not in ("", "false", "no", "none"))
    return "; ".join(f"{k}: {got.get('what') if got[k] is True else got[k]}".strip(": ")
                     for k in FAULTS if said(got.get(k)))[:200]


# what to keep out of a picture drawn again, by the fault the check found in the one before
AVOID = {"later": "{what}, modern objects, modern furniture, firearms, cannons, machinery, vehicles",
         "writing": "{what}, text, letters, words, writing, calligraphy, inscription, signs, numbers",
         "body": "deformed, extra limbs, extra fingers, missing limbs, melted face, bad anatomy"}


def avoid_of(fault):
    """The negative prompt for a redraw from a verdict like "later: folding chairs; writing: arabic letters": the
    thing the check saw, by name, and its kind. Before, every redraw got the same "nothing from a later age" and
    the same chairs came back."""
    out = []
    for part in fault.split("; "):
        key, _, what = part.partition(": ")
        if key in AVOID:
            out.append(AVOID[key].format(what=re.sub(r"[^\w ,'-]", " ", what)[:80]).strip(", "))
    return ", ".join(out)


def judge(todo, items, subject, cache_file):
    """An answer for every picture in todo, written to cache_file as it comes: first by the open model on this
    machine's GPUs (vision_local.py, no API calls), then by the Gemini key for any it could not answer. A picture
    already in the cache with the same bytes is never looked at again, in this run or the next: a run that stops
    goes on from the picture it reached instead of from the first one."""
    question = lambda x: FIT.format(subject=subject, line=items[x][1][:400], prompt=items[x][0][:300])
    # off until a model passes the canary: Qwen2.5-VL-3B missed it on every film and its load cost half an hour of GPU
    if todo and os.getenv("VISION_LOCAL", "0") == "1" and shutil.which("nvidia-smi"):
        test = canary(cache_file.parent)
        items = {**items, test: ("a wide empty desert at dawn", "The desert stretches out under the morning sun.", 0)}
        job = cache_file.with_name("vision_todo.json")
        job.write_text(json.dumps([{"path": str(x), "md5": md5(x), "question": question(x)} for x in [test, *todo]]))
        run = subprocess.run([sys.executable, "vision_local.py", job, cache_file], check=False)
        if run.returncode:
            print(f"  vision: the GPU model stopped (exit {run.returncode}), the Gemini key looks at the rest", flush=True)
        cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
        if "writing" not in faults(cache.get(test.name, {}).get("answer", "")):
            # the model said nothing of the big letters in the test picture: what it said of ours is not trusted
            print("  vision: the GPU model missed the writing in the test picture, the Gemini key judges instead", flush=True)
            cache = {k: v for k, v in cache.items() if not v.get("by", "").startswith("Qwen") or k == test.name}
            cache_file.write_text(json.dumps(cache, ensure_ascii=False))
    cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
    lock = threading.Lock()

    def look(group):
        parts = [FIT_MANY.format(subject=subject, n=len(group))]
        for k, path in enumerate(group, 1):
            parts += [f'Picture {k}. The narrator says: "{items[path][1][:400]}". It was drawn from: "{items[path][0][:300]}"', path]
        got = writer.see(parts) if len(group) > 1 else {"pictures": [writer.see([question(group[0]), group[0]])]}
        answers = got.get("pictures") or got.get("items") or [] if isinstance(got, dict) else got
        by_n = {int(a.get("n", k)): a for k, a in enumerate(answers, 1) if isinstance(a, dict) and str(a.get("n", k)).isdigit()}
        with lock:
            for k, path in enumerate(group, 1):
                if k in by_n and parse(by_n[k]) is not None:
                    cache[path.name] = {"md5": md5(path), "answer": json.dumps(by_n[k]), "by": f"gemini x{len(group)}"}
            cache_file.write_text(json.dumps(cache, ensure_ascii=False))
    # several pictures a call; one that the answer left out goes again on its own. The first group the API cannot
    # answer ends the check: before, the pool went on with every other picture, ten minutes each.
    looked = 0
    for size in (PICTURE_BATCH, 1):
        rest = [x for x in todo if not known(cache, x)]
        looked += len(rest)
        ex = ThreadPoolExecutor(3)
        try:
            list(ex.map(look, [rest[k:k + size] for k in range(0, len(rest), size)]))
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
    if looked:
        print(f"  {writer.usage()} for {len(todo)} pictures", flush=True)
    return cache


def canary(folder):
    """A test picture with big letters on it, looked at before ours: a model that answers false to every question
    (or copies the form) misses them, and then none of its answers count."""
    from PIL import Image, ImageDraw, ImageFont
    f = folder / "canary_writing.png"
    if not f.exists():
        img = Image.new("RGB", (768, 432), (196, 160, 110))
        font = ImageFont.load_default(size=120) if hasattr(ImageFont, "load_default") else None
        ImageDraw.Draw(img).text((60, 140), "ROME 1999", fill=(20, 20, 20), font=font)
        img.save(f)
    return f


def md5(path):
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


def known(cache, path):
    """A readable answer for these very bytes."""
    c = cache.get(path.name, {})
    return c.get("md5") == md5(path) and parse(c.get("answer", "")) is not None


def check_pictures(s, plans, folder):
    """Every picture looked at against its own sentence and its era (judge); one with a fault is drawn again with
    another seed, twice at most, and only the new picture is looked at again. The verdicts are kept per picture in
    picture_check_cache.json, so a stopped check goes on where it stopped. The result goes to picture_check.json for
    the quality check, so a film with pictures that miss their line is held, not offered.
    PICTURE_CHECK_LIMIT=10 looks at the first ten pictures only and PICTURE_REDRAW=0 draws nothing: a test of the
    check itself in minutes, on pictures already made."""
    subject = os.getenv("DOC_SUBJECT") or s["title"]
    items = {}
    for i, (ch, plan) in enumerate(zip(s["chapters"], plans)):
        flat = pictures_of(ch, plan)
        paths = visuals.pending([f[0] for f in flat], folder / "img" / f"{i:02d}", [f[2] for f in flat])[0]
        for k, ((p, beat, _), path) in enumerate(zip(flat, paths)):
            if path and path.exists():
                items[path] = (p, ch["shots"][beat][2], 101 + k)
    if os.getenv("PICTURE_CHECK_LIMIT"):
        items = dict(list(items.items())[:int(os.getenv("PICTURE_CHECK_LIMIT"))])
    cache_file = folder / "picture_check_cache.json"
    todo, verdict, unread = list(items), {}, []
    for attempt in range(3):
        cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
        here = [x for x in todo if x.exists()]
        cache = judge([x for x in here if not known(cache, x)], items, subject, cache_file)
        # a few calls given up at the time limit no longer throw the stage away (day 17: 36 of 167, and the whole
        # GPU session ran again); those pictures are left out of the count. Many of them: the API is down, a wait
        new = [x for x in here if not known(cache, x)]
        unread += new
        if len(unread) > UNREAD_MAX * len(items):
            raise SystemExit(f"service busy: picture check: no readable answer for {len(unread)} pictures "
                             f"({', '.join(x.name for x in unread[:5])})")
        verdict.update({x: "" if x in new else faults(cache[x.name]["answer"]) if x in here
                        else "the redraw did not arrive" for x in todo})
        todo = [x for x in todo if verdict[x]]
        fit = len(items) - len(todo) - len(unread)
        print(f"  pictures: {fit} of {len(items) - len(unread)} fit their line", flush=True)
        if not todo or attempt == 2 or os.getenv("PICTURE_REDRAW", "1") == "0":
            break
        if len(items) >= 20 and fit < REDRAW_FLOOR * (len(items) - len(unread)):
            # the pictures do not miss by a detail: the script and the pictures tell different stories (day 17, about
            # galaxies, fit 52 of 337; two redraws of 509 pictures took 2.3 GPU hours and it still failed)
            print(f"  pictures: under {REDRAW_FLOOR:.0%} fit, nothing is drawn again", flush=True)
            break
        for path in todo:  # the picture and everything made from it (cut out layers, pose frames)
            for f in path.parent.glob(f"{path.stem}.*"):
                f.unlink()
        kaggle_gpu.pictures([(f"{items[x][0]}, true to {subject}", items[x][2] + 1000 * (attempt + 1), x,
                              avoid_of(verdict[x])) for x in todo], [])
    (folder / "picture_check.json").write_text(json.dumps({
        "checked": len(items) - len(unread), "fit": len(items) - len(todo) - len(unread),
        "unread": [x.name for x in unread],
        "misses": [{"file": x.name, "line": items[x][1][:160], "problem": verdict[x],
                    "by": cache.get(x.name, {}).get("by", "")} for x in todo]},
        indent=1, ensure_ascii=False), encoding="utf-8")


def plan_gate(s, plans, voices, folder, pictures=True):
    """The twelve checks the edit plan decides (qa.measure: cuts, cards, captions, sound, pictures, pages), worked out
    on the GPU machine before any chapter is rendered: every chapter's shots as its chapter machine will make them,
    with nothing drawn. A film that would be held is stopped here, with the checks it misses, instead of after an
    hour of rendering on five machines; only loudness and movement still need the finished film."""
    os.environ["PLAN_ONLY"] = "1"
    try:
        chapters = []
        for i, (ch, (_, dur, words)) in enumerate(zip(s["chapters"], voices)):
            _labels["n"] = _kinetic["n"] = 0  # each chapter machine starts these counts again
            shots, _, mix = timeline(ch, dur, words, folder / "img" / f"{i:02d}", plans[i], first=i == 0)
            chapters.append((shots, mix))
    finally:
        os.environ.pop("PLAN_ONLY")
    got = qa.measure(folder, chapters, sum(dur + render.PAD for _, dur, _ in voices))
    if not pictures:  # before the pictures are drawn: that one is measured after their check
        got.pop("pictures that fit their line (%)", None)
    miss = qa.misses(got)
    (folder / "plan_gate.json").write_text(json.dumps({"measured": got, "misses": miss}, indent=1), encoding="utf-8")
    print(f"  plan: {len(got) - len(miss)} of {len(got)} checks pass before rendering", flush=True)
    if miss and STRICT and os.getenv("SMOKE") != "1":  # a smoke film goes on to test the render and the join
        raise SystemExit("plan gate: the film would be held, so nothing is rendered. " + "; ".join(miss))


def source_card(line, folder):
    """A picture line "source: <screenshot> | <outlet> | <date>" (documentary/) as a full screen card, or None when
    the screenshot is missing (the beat then keeps the picture before it)."""
    shot, outlet, date, _ = source_parts(line)
    if not Path(shot).exists():
        return None
    spec = {"kind": "source", "image": shot, "title": outlet, "sub": date}
    path = folder / f"card_{hashlib.md5(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:8]}.json"
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    return path


def timeline(ch, dur, words, folder, plan=None, first=False):
    """Shots for one chapter: every narration beat gets its picture with a few camera moves, so the shot changes every
    few seconds, then the edit plan lands on the exact words: captions on the picture, full screen cards cut in.
    Cut points snap to the music's beat. Returns shots, credits and the sound plan (effects, music, ambience)."""
    plan = plan or {}
    if PICTURES_ONLY():  # the words on the pictures stay; nothing full screen is cut in over the scene
        plan = {**plan, "elements": [x for x in plan.get("elements", []) if x[1].get("kind") not in CARDS]}
    secs = float(os.getenv("SECS_PER_IMAGE", "4"))
    times = [w[0] for w in words] or [0.0]
    at = lambda k: times[min(max(k, 0), len(times) - 1)]
    cum, starts = 0, []
    for _, n, *_ in ch["shots"]:
        starts.append(at(cum) if starts else 0.0)
        cum += n
    lens = [b - a for a, b in zip(starts, starts[1:] + [dur])]
    direct = sorted(plan.get("direct", []), key=lambda x: x[0])
    choice = lambda w: next((d for s, d in reversed(direct) if s <= w), {})
    beat_word = list(accumulate((n for _, n, *_ in ch["shots"]), initial=0))
    looks = [choice(w) for w in beat_word[:len(lens)]]
    pace = {"quick": 0.65, "normal": 1.0, "slow": 1.5}
    parts = [max(1, round(x / (secs * 1.2 * pace.get(d.get("pace"), 1.0)))) for x, d in zip(lens, looks)]

    use_clips = os.getenv("CLIPS", "1") == "1" and not PICTURES_ONLY()
    prompts = lit(ch, plan)
    real, credits = {}, []
    for i, p in enumerate(prompts):
        if p and p.lower().startswith("clip:") and use_clips:
            got = footage.clips(p[5:].strip(), min(3, parts[i]), folder.parent / "clips")
            if got:
                real[i] = got
                credits += [c for _, c in got]
    proof = {} if PICTURES_ONLY() else {i: source_card(p, folder) for i, p in enumerate(prompts)
                                         if p and p.lower().startswith("source:")}
    flat = pictures_of(ch, plan, skip=real)
    views = {i: [] for i in range(len(prompts))}
    for (p, i, _), pic in zip(flat, visuals.scenes([f[0] for f in flat], folder, [f[2] for f in flat])):
        if pic:
            views[i].append(pic)
            for x in [pic, *visuals.pose_files(pic)] if not PLAN_ONLY() else []:
                motion.prepare(x, p)
    base = [views[i][0] if views[i] else None for i in range(len(prompts))]
    pool, stock_credits = ([], []) if any(base) or real else visuals.stock(ch["visuals"], sum(parts), folder)

    shots, k, last = [], 0, next((b for b in base if b), None)
    for i, (img, length, n) in enumerate(zip(base, lens, parts)):
        look = looks[i]
        air = look.get("air") or motion.air(f"{prompts[i] or ''} {ch['shots'][i][2]}")
        air = None if air == "none" else air
        if i in real:
            for j in range(n):
                clip, _ = real[i][j % len(real[i])]
                shots.append([clip, length / n, (j // len(real[i])) * length / n])
            continue
        if proof.get(i):  # the article fills the screen briefly, then the beat's own picture takes over
            card = min(length, SOURCE_MAX) if length - SOURCE_MAX >= 1.5 else length
            shots.append([proof[i], card, 0.0])
            length -= card
            if length <= 0:
                continue
            n = max(1, round(length / secs))
        pics = views[i]
        n = max(n, len(pics), math.ceil(length / SAME_MAX))
        # a beat too slow for its pictures in a row shows them in turn (a b c a b c): in a row its three pictures of
        # a 29 s beat stayed 9.75 s each (day 13), 8.33 s on day 18, and no neighbour had room to take any of it
        turns = pics and length / len(pics) > SAME_MAX
        for j in range(n):
            if not img and pool:
                last, k = pool[k % len(pool)], k + 1
            last = (pics[j % len(pics)] if turns else pics[j * len(pics) // n]) if pics else img or last
            if last is None:
                raise RuntimeError(f"no visuals for chapter '{ch['title']}', check internet or the visuals line")
            # the first shot of a beat plays its poses (render does that), the next ones hold the final pose
            moved = visuals.pose_files(last) if j or not pics else []
            move = look.get("move")  # the director's move opens the beat, the next framings vary from it
            move = writer.MOVES[(writer.MOVES.index(move) + 2 * j) % 7] if move and j else move
            shots.append([moved[-1] if moved else last, length / n, 0.0, {"air": air, **({"move": move} if move else {})}])
    if not first and len(shots[0]) > 3:
        shots[0][3]["intro"] = "sparkle"

    pics = list(dict.fromkeys(x for v in views.values() for x in v))
    captions = []  # drawn once the cuts are final and it is known how long each stays on
    for word, e in sorted(plan.get("elements", []), key=lambda x: x[0]):
        t = at(word)
        if e.get("kind") in CARDS and dur - t > 2.0:
            e, credit = card_spec(e, folder, pics)
            credits += [credit] if credit else []
            if isinstance(e, Path):
                shots = cut_in(shots, t, e, min(3.5, dur - t))
                continue
        if e.get("kind") in OVERLAYS:
            placed = put_caption(shots, t, e)
            if placed and e["kind"] in ("caption", "title"):
                captions.append((placed, word))

    sections, beats = sound.plan([(at(w), m) for w, m in plan.get("moods", [])], dur, ch["title"])
    edges = list(accumulate(x[1] for x in shots))[:-1]
    for i, b in enumerate(edges):
        near = min(beats, key=lambda g: abs(g - b), default=b)
        card_start = shots[i + 1][0].suffix == ".json"  # a card stays on its word, the music adapts around it
        if not card_start and abs(near - b) < 0.25 and shots[i][1] + near - b > 1 and shots[i + 1][1] - (near - b) > 1:
            shots[i][1] += near - b
            shots[i + 1][1] -= near - b
    shots = break_long_runs(shots)
    starts = [at(w) for w, _ in plan.get("lines", [])]
    sentence = lambda t: next((x for x in starts if x > t + 0.5), dur)
    held = hold_captions(shots, sentence if os.getenv("CAPTION_SPAN", "next") == "sentence" else lambda t: dur)
    for c, word in captions:
        e = {k: v for k, v in c.items() if k not in ("_t", "held", "from", "dur")}
        got = kinetic(e, folder, choice(word).get("caption_fx"), c.get("dur")) or (
            tier2(e, folder) if e["kind"] == "caption" else e)
        for x in held.get(id(c), [c]):
            x.update(got)
    cuts = [(at(w), d["cut"]) for w, d in direct if d.get("cut")]
    fx_events = plan_fx(shots, ch, folder, [at(w) for w in plan.get("turns", [])], first, cuts,
                        [at(w) for w, d in direct if d.get("leak")][:2], plan.get("open"))
    t = 0.0
    for shot in shots:  # a caption keeps its word after the cuts moved: "at" is seconds into the shot
        cap = shot[3].get("caption") if len(shot) > 3 else None
        if cap and not cap.get("held"):
            cap["at"] = round(min(max(0.0, cap["_t"] - t), max(0.0, shot[1] - 1.2)), 3)
        t += shot[1]

    events, t = [], 0.0
    for shot in shots:
        extra = shot[3] if len(shot) > 3 else {}
        if extra.get("intro"):
            events.append((t, "sparkle"))
        if extra.get("caption") and not extra["caption"].get("held"):
            c = t + extra["caption"].get("at", 0)
            kind = extra["caption"].get("kind")
            fx_kind = extra["caption"].get("fx")
            events += [(c + d, n) for d, n in FX_SOUND[fx_kind]] if fx_kind else {
                "title": [(c, "swell"), (c + 0.35, "hit")], "headline": [(c, "paper"), (c + 0.1, "hit")]}.get(
                kind, [(c + 0.15, "pop")])
        if shot[0].suffix == ".json":
            spec = json.loads(shot[0].read_text(encoding="utf-8"))
            events += [(t + d, name) for d, name in CARD_SOUND.get(spec["kind"], [(0, "whoosh")])]
            events += [(t + 1.0, "pop")] if spec.get("circle") else []
            events += [(t + 0.3 + 0.35 * k, "pin") for k in range(len(spec.get("places", [])))]
            events += [(t + 0.3 + 0.35 * k, "pop") for k in range(len(spec.get("items", spec.get("events", []))))]
        t += shot[1]
    for word in plan.get("turns", []):
        if all(abs(at(word) - x) > 1.5 for x, name in events if name == "hit"):
            events += [(at(word) - 0.35, "swell"), (at(word), "hit")]  # the riser ends on the turn
    events += [(at(w), f"moments/{m}") for w, m in plan.get("sounds", [])]  # a scream, a heartbeat, swords
    for w, name in plan.get("accents", []):  # the director's hits, kept clear of the ones already there
        if all(abs(at(w) - x) > 1.2 for x, _ in events):
            events.append((at(w), name))
    if plan.get("drop") is not None:
        events.append((at(plan["drop"]), "drop"))
    events += fx_events
    scenes = [(at(w), a) for w, a in plan.get("ambience", [])]
    return shots, credits + stock_credits, (sorted(events), sections, scenes)


def plan_fx(shots, ch, folder, turns, first, cuts=(), glow=(), opening=None):
    """Where the Remotion transitions and HyperFrames titles go (fx.py), written into the shots for render.py:
    the chapter name written on by hand over the opening, a page flip from the last chapter into this one, and at a
    turn of the story a transition on the nearest cut (or a light leak when no cut is near). When the director chose
    them (cuts: [(time, kind)], glow: light leak times, opening: the chapter's transition), its choices are used
    instead of the turns. Returns their sounds."""
    if not shots or len(shots[0]) < 4 or os.getenv("FX", "1") != "1":
        return []
    style = fx.KINDS.get(os.getenv("STYLE", ""), fx.KINDS["default"])
    picture = lambda s: len(s) > 3 and s[0].suffix.lower() in (".jpg", ".png")
    lead, events = shots[0][3], []
    if os.getenv("FX_TITLES", "1") == "1":
        look = "title" if os.getenv("STYLE") == "storybook" else "prism"
        name = (ch.get("card") or ch["title"]).strip()
        got = fx.frames(look, {"text": name}, folder / "fx" / f"{look}_{fx.key(look, name)}")
        if got:
            lead["fx_title"] = str(got)
    if not first and picture(shots[0]):
        if opening == "book-flip" and os.getenv("STYLE") != "storybook":  # a page turn only suits the storybook look
            opening = None
        lead["fx_open"] = list(dict.fromkeys([opening, *style["open"]])) if opening else style["open"]
        events.append((0.0, fx.SOUND.get(lead["fx_open"][0]) or "whoosh"))
    edges = list(accumulate(s[1] for s in shots))[:-1]
    leaks = [round(max(0.3, t - 0.3), 2) for t in glow]
    wanted = [(t, [k, *style["turn"]]) for t, k in cuts] or [(t, style["turn"]) for t in turns]
    last_cut = -9.0
    for tt, kinds in wanted:
        if tt - last_cut < 6:  # two transitions close together feel like a slideshow
            continue
        near = [i for i, b in enumerate(edges, 1) if abs(b - tt) < 1.2 and picture(shots[i - 1]) and picture(shots[i])
                and shots[i - 1][1] > 1.2 and shots[i][1] > 1.2 and "fx_turn" not in shots[i][3]]
        if near:
            i = min(near, key=lambda i: abs(edges[i - 1] - tt))
            shots[i][3]["fx_turn"] = list(dict.fromkeys(kinds))
            events.append((edges[i - 1] - 0.4, fx.SOUND.get(kinds[0]) or "whoosh"))
            last_cut = tt
        elif tt > 1.0 and not cuts:
            leaks.append(round(tt - 0.6, 2))
    if leaks:
        lead["fx_leaks"] = leaks
    return [(t, n) for t, n in events if n]


def name(e):
    """A short readable name of an element for edit_plan.md."""
    if e.get("places"):
        return ", ".join(p.get("name", "") for p in e["places"])
    if e.get("kind") == "card":
        return f"{str(e.get('card', '')).split('.', 1)[-1]}: {writer.headline(e)}"
    if e.get("kind") == "calendar":
        return f"{e.get('month', '')} {e.get('day', '')} {e.get('year', '')}".replace("  ", " ").strip()
    return str(e.get("title") or e.get("value") or e.get("text") or e.get("query") or "")[:60]


def write_plan(folder, script, plans, voices):
    """edit_plan.md: what lands on screen and in the sound for every sentence, when and why."""
    out = [f"# Edit plan: {script['title']}", ""]
    for ch, plan, (_, _, words) in zip(script["chapters"], plans, voices):
        times = [w[0] for w in words] or [0.0]
        at = lambda k: times[min(k, len(times) - 1)]
        out += [f"## {ch['title']}", "", "| time | sentence | on screen | why | mood | sound |", "|---|---|---|---|---|---|"]
        elements = dict(plan.get("elements", []))
        moods, places = dict(plan.get("moods", [])), dict(plan.get("ambience", []))
        sounds = plan.get("sounds", [])
        for k, (word, line) in enumerate(plan.get("lines", [])):
            nxt = plan["lines"][k + 1][0] if k + 1 < len(plan["lines"]) else 10 ** 9
            hits = [e for w, e in elements.items() if word <= w < nxt]
            shown = "; ".join(f"{e['kind']}: {name(e)}".strip() for e in hits)
            why = "; ".join(e.get("why", "") for e in hits if e.get("why"))
            turn = " (turn)" if word in plan.get("turns", []) else ""
            heard = ", ".join([places.get(word, "")] + [m for w, m in sounds if word <= w < nxt]).strip(", ")
            out.append(f"| {at(word):.1f}s | {line[:80]} | {shown} | {why} | {moods.get(word, '')}{turn} | {heard} |")
        out.append("")
    (folder / "edit_plan.md").write_text("\n".join(out), encoding="utf-8")


def thumb_spec(folder, s):
    """The thumbnail's words: research/thumbnail.json, made from the claims now for a film researched before it
    existed; the outline's thumb text as the question when there are no claims or no calls."""
    spec, claims = folder / "research" / "thumbnail.json", folder / "research" / "claims.json"
    if not spec.exists() and claims.exists() and os.getenv("LLM_API_KEY"):
        sys.path.insert(0, str(Path(__file__).parent / "documentary"))
        import research
        try:
            research.thumbnail_spec(s.get("title", folder.name), json.loads(claims.read_text(encoding="utf-8")), spec.parent)
        except (Exception, SystemExit) as err:
            print(f"  thumbnail numbers not chosen ({str(err)[:80]}), the thumbnail keeps the outline's words")
    if spec.exists():
        return json.loads(spec.read_text(encoding="utf-8"))
    name = re.split(r"[:?!]| - ", s.get("title", folder.name))[0]  # the battle's name as the poster's big words
    return {"design": "cinematic", "name": name, "tagline": s["thumb"]}


def build(folder):
    t0 = time.time()
    if os.getenv("LLM_API_KEY"):
        writer.add_pictures(folder)
    s = writer.read_script(folder / "script.md")
    print(f"build: {s['title']}")
    # the edit plan only needs the script text, so Gemini plans while the Mac speaks (a busy Gemini cost an hour
    # when the two ran one after the other)
    with ThreadPoolExecutor(2) as ex:
        planning = ex.submit(writer.edits, folder, s) if os.getenv("EDIT", "1") == "1" and os.getenv("LLM_API_KEY") else None
        get_plans = lambda: planning.result() if planning else [{}] * len(s["chapters"])
        if os.getenv("CLOUD") == "1":  # on Kaggle the voice and the pictures share the GPUs, so one after the other
            voices = voice.narrate(s["chapters"], folder)
            spoken(s, voices)
            plans = get_plans()
            # the plan is known once the voice is: a film the plan gate would hold draws and checks no picture (day 6
            # spent its pictures, two picture checks and the day's Gemini calls, then the gate held it for captions)
            if not os.getenv("RENDER_PART"):
                plan_gate(s, plans, voices, folder, pictures=False)
            on_kaggle(s, plans, folder)
            # only the GPU stage checks: a chapter machine has no GPU to redraw on, and five of them checking the same
            # pictures at once deleted the ones they disliked and spent the vision quota five times over
            if os.getenv("PICTURE_CHECK", "1") == "1" and not os.getenv("RENDER_PART"):
                check_pictures(s, plans, folder)
                plan_gate(s, plans, voices, folder)
        else:  # the pictures need only the prompts and the moods, so Kaggle draws them while the Mac is still speaking
            drawing = ex.submit(lambda: on_kaggle(s, get_plans(), folder))
            voices = voice.narrate(s["chapters"], folder)
            spoken(s, voices)
            plans = get_plans()
            drawing.result()
    write_plan(folder, s, plans, voices)
    if os.getenv("STOP_AFTER") == "pictures":  # the cloud GPU stage ends here; the render runs on a CPU machine
        print(f"voice and pictures ready: {folder}", flush=True)
        return
    laps = {"voice": time.time() - t0}
    (folder / "chapters").mkdir(exist_ok=True)
    # in the cloud every chapter renders on its own machine at the same time: RENDER_PART=<n> renders only chapter n,
    # RENDER_PART=join takes the chapters already made and puts the film together
    part = os.getenv("RENDER_PART")

    def finish(i, shots, mix, audio, dur, words):
        """Sound and render of one chapter, run while the next chapter's pictures are drawn."""
        made = [os.path.getmtime(x[0]) for x in shots]  # a redrawn picture means a new chapter clip
        key = hashlib.md5(f"{shots}{made}{mix}{audio}{os.getenv('HEIGHT')}".encode()).hexdigest()[:8]
        out = folder / "chapters" / f"{i:02d}_{key}.mp4"
        # chapters render in order, so the last frame of the one before is there for the page flip
        hold, last = folder / "chapters" / f"{i - 1:02d}_last.png", folder / "chapters" / f"{i:02d}_last.png"
        if part is not None and i and not hold.exists():
            # rendered side by side, the chapter before is not done yet: its last picture stands in for its last frame
            ch, plan = s["chapters"][i - 1], plans[i - 1]
            before = [x for x in visuals.pending([f[0] for f in pictures_of(ch, plan)], folder / "img" / f"{i - 1:02d}")[0]
                      if x and x.exists()]
            if before:
                w, h = visuals.size()
                render.ffmpeg("-i", before[-1], "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}",
                              "-frames:v", 1, hold)
        edge = {"hold": hold if i else None, "last": last}
        if os.getenv("SOUND", "1") == "0":
            render.chapter(shots, audio, dur, words, out, **edge)
        elif not out.exists():
            mixed, clean = out.with_suffix(".wav"), out.with_suffix(".voice.wav")
            sound.mix(render.clean_voice(audio, clean), dur + render.PAD, *mix, mixed)
            render.chapter(shots, mixed, dur, words, out, mixed=True, **edge)
            mixed.unlink()
            clean.unlink()
        print(f"  render {i + 1}/{len(voices)} done", flush=True)
        return out, (shots, mix)

    credits, cover, jobs, done, kinds = [], None, [], [], {}
    if part == "join":  # each chapter machine left its clip and its plan; nothing is drawn or rendered again
        for i in range(len(voices)):
            got = json.loads((folder / "chapters" / f"{i:02d}_cloud.json").read_text(encoding="utf-8"))
            kinds.update(got.get("kinds", {}))
            shots = [(Path(x[0]), *x[1:]) for x in got["shots"]]
            cover = cover or (Path(got["cover"]) if got["cover"] else None)
            credits += [c for c in got["credits"] if c not in credits]
            done.append((folder / "chapters" / f"{i:02d}_cloud.mp4", (shots, got["mix"])))
    else:
        with ThreadPoolExecutor(1) as ex:
            for i, (ch, (audio, dur, words)) in enumerate(zip(s["chapters"], voices)):
                if part is not None and int(part) != i:
                    continue
                print(f"  visuals {i + 1}/{len(voices)}: {dur / 60:.1f} min", flush=True)
                shots, cr, mix = timeline(ch, dur, words, folder / "img" / f"{i:02d}", plans[i], first=i == 0)
                cover = cover or next((x[0] for x in shots if x[0].suffix == ".jpg"), None)
                credits += [c for c in cr if c not in credits]
                jobs.append(ex.submit(finish, i, shots, mix, audio, dur, words))
                if part is not None:  # what the join needs from this chapter, next to its clip (cards are made here)
                    specs = {str(x[0]): json.loads(x[0].read_text(encoding="utf-8")) for x in shots if x[0].suffix == ".json"}
                    (folder / "chapters" / f"{i:02d}_plan.json").write_text(json.dumps(
                        {"shots": shots, "mix": mix, "credits": cr, "cover": cover, "kinds": specs}, default=str),
                        encoding="utf-8")
            visuals.release()
            laps["visuals"] = time.time() - t0 - sum(laps.values())
            done = [j.result() for j in jobs]
    if part not in (None, "join"):
        print(f"chapter {int(part) + 1} rendered", flush=True)
        return
    clips = [c for c, _ in done]
    starts = list(accumulate((dur + render.PAD for _, dur, _ in voices[:-1]), initial=0.0))
    t = starts[-1] + voices[-1][1] + render.PAD

    render.join(clips, folder / "final.mp4")
    laps["render"] = time.time() - t0 - sum(laps.values())
    render.srt([v[2] for v in voices], starts, folder / "subtitles.srt")
    own = {k: p.with_suffix(".fg.png") if k != "main" and p.with_suffix(".fg.png").exists() else p
           for k, p in thumb_pictures(folder)[0].items() if not visuals.blank(p)}  # a warrior cut out when Kaggle could
    visuals.thumbnail(cover, thumb_spec(folder, s), folder / "thumbnail.jpg", own)
    qa.report(folder, [x for _, x in done], t, laps, kinds)
    if os.getenv("LLM_API_KEY"):
        try:  # the video is finished; a busy Gemini only delays the description, which `make.py build` redoes
            writer.youtube_meta(s, starts, credits, folder / "youtube.txt")
        except (Exception, SystemExit) as err:
            print(f"  youtube.txt not written ({str(err)[:80]}), run the same build again later to write it")
    if os.getenv("META", "1") == "1":
        try:  # titles, description and tags from YouTube research, written by the strongest Kaggle model
            meta.pack(folder, s, starts, credits)
        except (Exception, SystemExit) as err:
            print(f"  youtube pack not made ({str(err)[:100]}), the dashboard can make it later")
    print(f"done: {folder / 'final.mp4'} ({t / 60:.1f} min video, built in {(time.time() - t0) / 60:.1f} min)")
    print("  time per minute of video: " + ", ".join(f"{k} {v / max(t / 60, 0.01) / 60:.1f} min" for k, v in laps.items()))


def pending(path, count):
    topics = [l.strip() for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    return [t for t in topics if not (folder_for(t) / "final.mp4").exists()][:count]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Long history documentary maker")
    ap.add_argument("mode", choices=["script", "build", "auto", "check"])
    ap.add_argument("target", nargs="?", help="topic (script, auto) or output folder (build)")
    ap.add_argument("--file", help="topics file, one topic per line")
    ap.add_argument("--count", type=int, default=2)
    ap.add_argument("--minutes", type=int, default=int(os.getenv("MINUTES", "60")))
    a = ap.parse_args()

    made = []
    if a.mode == "check":  # only the picture check, on the pictures already in the folder (cloud.py check)
        s = writer.read_script(Path(a.target) / "script.md")
        check_pictures(s, writer.edits(Path(a.target), s), Path(a.target))
        sys.exit()
    if a.mode == "build":
        build(Path(a.target))
        made.append(Path(a.target))
    else:
        for topic in pending(a.file, a.count) if a.file else [a.target]:
            folder = script(topic, a.minutes)
            if a.mode == "auto":
                build(folder)
                made.append(folder)
    if sys.stdin.isatty():
        for folder in made:
            clean.ask(folder)
