"""Kahaniverse: a Hindi story of 9 to 15 minutes from one premise, in the History Studio script format.

The narration is written in Devanagari (what the voice reads) and, word for word, in Roman Hinglish (what the viewer
reads on screen and what the word aligner listens for). script.md holds the Roman text; parts/hindi.json maps every
Roman paragraph to its Devanagari one, and voice.py speaks that. Both have the same words in the same order, so a
word's time from the voice is the time of its Roman caption.
Five kinds of story (betrayal, rich and poor, rags to riches by hard work, a stubborn secret, love and sacrifice),
told in four acts: the hook, the trouble, the turn, the lesson. A chapter that says a sentence twice is written again,
and one that comes back short is continued with new events, never filled up with the old ones.
"""
import json
import os
import re

import writer
from write import repeats

SPOKEN = int(os.getenv("HINDI_WPM", "140"))  # Devanagari words a minute in the narrator's calm pace
WORDS = int(os.getenv("WORDS_PER_BEAT", "16"))  # one picture for every sentence or two

GENRES = {
    "betrayal": "dhokha: someone trusted (a brother, a friend, a partner, a son) betrays, and the truth comes back",
    "amiri-garibi": "amiri garibi: a rich and a poor life meet; pride, kindness and what money cannot buy",
    "mehnat": "mehnat: a poor person rises to crores by years of honest hard work, step by believable step",
    "zid": "zid aur suspense: a stubborn habit or secret that nobody understands, until the end explains it",
    "pyar": "pyar aur qurbani: love and sacrifice inside a family or between two people, told with restraint",
}

OUTLINE = """Plan a {minutes} minute Hindi story video for the YouTube channel Kahaniverse.
Premise: {premise}
Kind of story: {genre}
It is fiction, set in today's India or Pakistan in an ordinary town or village, with people who feel real.
Four acts in {n} chapters:
1. The hook: open on the strangest or most painful moment of the story, then go back. The first lines raise one
   question the viewer must have answered.
2. The trouble: who these people are, what they want, what stands in the way; it gets worse.
3. The turn: the choice, the betrayal or the secret that changes everything, step by step, with dialogue.
4. The lesson: what happened years later; it answers the opening question and ends on one quiet line to remember.
(With more chapters the trouble and the turn get the extra ones.)
Every chapter must move the story to a new place, time or event. Nothing in one chapter repeats another.
The hook line goes on screen for the whole video, like "Chacha har raat 10 ROTIYAN kyun jalate the?": a question in
Roman Hinglish, under 55 characters, one or two key words in capitals.
The title makes a viewer need to click and is true to the story: Roman Hinglish, under 70 characters, a curiosity gap
or an emotional stake ("Garib Ladke Ne Crorepati Ka Inaam Kyun Thukra Diya?"), no "kahani" or "story" in it.
Give every person who appears a fixed look in English for the illustrator: age, build, face, hair, clothes with
colours. It must stay the same in every picture, so be specific ("62 year old thin man, white beard, white kufi cap,
cream kurta, red checked scarf on the shoulder").
Return JSON: {{"title": "...", "hook": "...", "thumb": "2 to 4 Roman Hinglish words", "question": "...",
"twist": "...", "moral": "...", "cast": [{{"name": "...", "look": "..."}}], "places": [{{"name": "...",
"look": "English description of the place, its light and its colours"}}], "chapters": [{{"title": "Roman Hinglish",
"card": "2 to 4 words", "brief": "what happens in it and how it ends"}}]}}"""

CHAPTER = """You are writing chapter {i} of {n} of the Hindi story "{title}" for the channel Kahaniverse.
All chapters: {plan}
This chapter: {chapter}. {brief}
People: {cast}
The story before this chapter ended with: {prev}

Write about {words} spoken Hindi words, told by one calm, warm narrator, the way an elder tells a story at night.
- Simple everyday Hindi (Hindustani), the words people speak at home; no heavy Sanskrit and no English sentences.
- Short sentences, many under ten words. Some dialogue in quotes, said by the people themselves.
- Show feelings through what people do and say, not by naming them. No preaching before the last chapter.
- Every sentence moves the story on: a new event, a detail, a decision. Never say a sentence, a fact or a phrase
  twice, in this chapter or after the chapters before. No filler, no summing up, no "dosto", no greeting.
- End every sentence with ".", "?" or "!" (never "।"). Write numbers in words.
{extra}
Give every paragraph twice: "hi" in Devanagari, and "roman" the same words in Roman Hinglish, word for word, the way
Indians type Hindi on a phone ("Maalik ne hisaab dekha."). Both must have the same number of words in the same
order and the same punctuation; never join or split a word in one of them.
Return JSON: {{"paragraphs": [{{"hi": "...", "roman": "..."}}]}}"""

MORE = """This chapter of the Hindi story "{title}" has {have} words and needs about {words}. Write {gap} more words
that continue it from where it stops, with new events and details only, never restating what it already says.
Same rules: simple spoken Hindi, short sentences, sentences end with ".", "?" or "!", numbers in words, and every
paragraph as "hi" (Devanagari) and "roman" (the same words in Roman Hinglish, word for word).
Return JSON: {{"paragraphs": [{{"hi": "...", "roman": "..."}}]}}

CHAPTER SO FAR
{text}"""

REWRITE = """Rewrite this chapter of the Hindi story "{title}" so that it says each thing once. Found: {problems}.
Keep its events, about {words} words, the same rules, every paragraph as "hi" and "roman" word for word.
Return JSON: {{"paragraphs": [{{"hi": "...", "roman": "..."}}]}}

CHAPTER
{text}"""

ROMAN = """Write each Hindi paragraph below in Roman Hinglish, word for word, the way Indians type Hindi on a phone.
Exactly the same number of words as the Hindi, in the same order, with the same punctuation.
Return JSON: {{"roman": ["...", "..."]}} with exactly {n} items.

{pars}"""

SHOTS = """Pictures for the Hindi story "{title}", one for each numbered beat of narration below (Roman Hinglish).
For each beat describe in English the one picture on screen, as a still from a 3D animated family film: who is in it,
what they do, their expression, the place, the time of day and the light. Whenever a person below is in the picture,
write their full look from this list, word for word, every time:
{cast}
Places: {places}
Show exactly what the beat says. Faces close enough to read the feeling in half of the pictures, wide scenes in the
rest. No text, letters or signs in the picture.
Return JSON: {{"prompts": ["...", "..."]}} with exactly {n} prompts.

{beats}"""

HOOK = ("This opening decides whether a viewer stays. Its first sentence is the strangest or most painful moment of "
        "the story ({question}), told plainly. Then go back to where it began. Hint at the twist ({twist}) without "
        "telling it. End the chapter so the viewer has to know what happens next.")

DEVANAGARI = re.compile(r"[\u0900-\u097f]")
VOWELS = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
          "ऋ": "ri"}
SIGNS = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ृ": "ri",
         "ं": "n", "ँ": "n", "ः": "h"}
LETTERS = dict(zip("क ख ग घ ङ च छ ज झ ञ ट ठ ड ढ ण त थ द ध न प फ ब भ म य र ल व श ष स ह".split(),
                   "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h".split()))
NUKTA = {"क": "q", "ख": "kh", "ग": "gh", "ज": "z", "ड": "r", "ढ": "rh", "फ": "f"}


def romanize(word):
    """A last resort when the model's Roman line does not match the Hindi one: a plain letter by letter Hinglish,
    with the short "a" left off at the end of a word the way it is spoken."""
    out, i = "", 0
    while i < len(word):
        ch, nxt = word[i], word[i + 1:i + 2]
        if ch in LETTERS:
            sound = LETTERS[ch]
            if nxt == "\u093c":  # nukta: क़ ज़ फ़ ड़
                sound, i = NUKTA.get(ch, sound), i + 1
                nxt = word[i + 1:i + 2]
            out += sound
            if nxt == "्":
                i += 1
            elif nxt not in SIGNS and DEVANAGARI.match(nxt or "x"):
                out += "a"
        elif ch in VOWELS:
            out += VOWELS[ch]
        elif ch in SIGNS:
            out += SIGNS[ch]
        elif ch not in "्\u093c":
            out += ch
        i += 1
    return re.sub(r"aa(?=[^a-z]*$)", "a", re.sub(r"ee(?=[^a-z]*$)", "i", out))


def matched(pars):
    """The chapter's paragraphs as (hindi, roman) with the same words; a Roman line that came back with a different
    word count is asked for once more, then made letter by letter."""
    pars = [(p.get("hi", "").replace("।", ".").strip(), p.get("roman", "").replace("।", ".").strip()) for p in pars]
    pars = [(h, r) for h, r in pars if h]
    bad = [k for k, (h, r) in enumerate(pars) if len(h.split()) != len(r.split()) or DEVANAGARI.search(r)]
    if bad:
        got = writer.llm(ROMAN.format(n=len(bad), pars="\n\n".join(pars[k][0] for k in bad)), as_json=True, temp=0.2)
        for k, r in zip(bad, got.get("roman", [])):
            pars[k] = (pars[k][0], r)
    for k, (h, r) in enumerate(pars):
        if len(h.split()) != len(r.split()) or DEVANAGARI.search(r):
            made = " ".join(romanize(w) for w in h.split())
            pars[k] = (h, re.sub(r"(^|[.?!] )([a-z])", lambda m: m.group(1) + m.group(2).upper(), made))
    return pars


def plain(pars):
    return "\n\n".join(r for _, r in pars)


def script(title, minutes, folder, premise="", genre=""):
    """script.md (Roman Hinglish) and parts/hindi.json (Roman paragraph to Devanagari) for one story."""
    parts = folder / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    n = max(4, min(6, round(minutes / 2.5)))
    f = parts / "outline.json"
    if not f.exists():
        writer.say(f"planning {n} chapters")
        plan = writer.llm(OUTLINE.format(minutes=minutes, premise=premise or title, n=n,
                                         genre=GENRES.get(genre, genre or "any of: " + "; ".join(GENRES.values()))),
                          as_json=True, temp=0.8, role="write")
        f.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    plan = json.loads(f.read_text(encoding="utf-8"))
    chapters = plan["chapters"]
    words = minutes * SPOKEN // len(chapters)
    cast = "\n".join(f"- {c['name']}: {c['look']}" for c in plan.get("cast", []))
    places = "; ".join(f"{p['name']}: {p['look']}" for p in plan.get("places", []))
    summary = " | ".join(f"{i}. {c['title']}" for i, c in enumerate(chapters, 1))
    prev, said, hindi = "(this is the opening)", "", {}
    md = [f"# {plan['title']}", f"thumb: {plan['thumb']}", f"hook: {plan['hook']}", ""]
    for i, c in enumerate(chapters, 1):
        f = parts / f"ch{i:02d}.json"
        if not f.exists():
            writer.say(f"writing chapter {i} of {len(chapters)}")
            extra = (HOOK.format(question=plan.get("question", ""), twist=plan.get("twist", "")) if i == 1 else
                     f"Reveal the twist ({plan.get('twist', '')}), answer the opening question and end on the lesson "
                     f"({plan.get('moral', '')}) in one quiet last line, without preaching." if i == len(chapters)
                     else "End so that the next chapter is needed.")
            ask = lambda prompt: matched(writer.llm(prompt, as_json=True, temp=0.8, role="write").get("paragraphs", []))
            pars = ask(CHAPTER.format(i=i, n=len(chapters), title=plan["title"], plan=summary, chapter=c["title"],
                                      brief=c.get("brief", ""), cast=cast, prev=prev, words=words, extra=extra))
            have = sum(len(h.split()) for h, _ in pars)
            if have < 0.8 * words:  # asked once: filling a chapter up is what made the old films repeat
                writer.say(f"chapter {i} has {have} of {words} words, asking for more")
                pars += ask(MORE.format(title=plan["title"], have=have, words=words, gap=words - have,
                                        text="\n\n".join(h for h, _ in pars)))
            problems = repeats(plain(pars), said)
            if problems:
                writer.say(f"chapter {i} says things twice ({len(problems)}), written again")
                again = ask(REWRITE.format(title=plan["title"], problems="; ".join(problems[:8]), words=words,
                                           text="\n\n".join(h for h, _ in pars)))
                pars = again if len(repeats(plain(again), said)) < len(problems) else pars
            f.write_text(json.dumps(pars, ensure_ascii=False, indent=1), encoding="utf-8")
        pars = json.loads(f.read_text(encoding="utf-8"))
        said += "\n" + plain(pars)
        prev = " ".join(h for h, _ in pars)[-500:]

        groups = [[b for par in writer.beats(r, WORDS) for b in par] for _, r in pars]
        hindi.update((" ".join(r.split()), h) for h, r in pars)
        beats = [b for g in groups for b in g]
        f = parts / f"shots{i:02d}.json"
        if not f.exists():
            writer.say(f"picture list for chapter {i} of {len(chapters)}")
            got = writer.llm(SHOTS.format(title=plan["title"], cast=cast, places=places, n=len(beats),
                                          beats="\n".join(f"{k}. {b}" for k, b in enumerate(beats, 1))),
                             as_json=True, temp=0.6, fast=True)["prompts"]
            f.write_text(json.dumps((got + [c["title"]] * len(beats))[:len(beats)], ensure_ascii=False), encoding="utf-8")
        pics = json.loads(f.read_text(encoding="utf-8"))
        md += [f"## {c['title']}", f"card: {c.get('card') or c['title']}", f"visuals: {c['title']}", ""]
        pics = iter(pics)
        for g in groups:  # a paragraph of the story stays one paragraph: the voice pauses between them, not between beats
            md += [line for beat in g for line in (f"> {next(pics)}", beat)] + [""]
    (parts / "hindi.json").write_text(json.dumps(hindi, ensure_ascii=False, indent=1), encoding="utf-8")
    (folder / "script.md").write_text("\n".join(md), encoding="utf-8")
    total = sum(len(s.split()) for s in hindi.values())
    print(f"  script: {total} words, about {total / SPOKEN:.1f} minutes, {len(chapters)} chapters", flush=True)
    return folder / "script.md"
