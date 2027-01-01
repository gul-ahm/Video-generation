"""The script of a documentary, written only from the claims ledger, and its picture list.

It is told as a story in the channel's voice (voice.md), in the shape of yt-script: a hook of the first 15 seconds
picked by hookscore from five, one sentence of what the film will show, chapters of one idea each that end on an
open question, and a payoff that answers the hook with one ask at the end. A fact is told once in the film: the
ledger's restatements are folded before the plan, every chapter is shown what the film already told, and a chapter
that still repeats itself or uses a phrase the voice forbids is rewritten once (parts/voice_check.json).

Every chapter is given the claims it may use, with their status: a "confirmed" claim is told as fact, a "reported"
one names who reported it, an "alleged" or "disputed" one is told as an allegation with both sides. "Unverified"
claims (one popular site, no historian behind them) are left out, so legends copied from blog to blog stay out. The length is
held to the voice's real pace (188 words a minute): a chapter that comes back short is sent back for more.
Pictures are literal: a beat that rests on an article shows that article's screenshot, with the very words the
narration rests on marked in yellow when they can be found on the page; the others get a realistic scene of what the
sentence says (no metaphors, no children, no animals the story does not have). A religious claim names its Sunni
book when it is told.
Story mode (few sources about the subject): beyond the claims the script may tell what the traditional accounts say,
and every such sentence says so in the narration, that no strong source has been found for it yet. A book or a
scholar is named only when the claims name them; none is ever made up.
"""
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

import assets
import research
import writer

SPOKEN = 188
# beats between two article screenshots; at 1 nearly every other beat was a page and half the film was screenshots
GAP = int(os.getenv("DOC_SOURCE_GAP", "4"))
WORDS = int(os.getenv("WORDS_PER_BEAT", "22"))  # a scene: one sentence or two, and its own picture
REFERENCE = ("wikipedia.org", "wikisource.org", "britannica.com", "worldhistory.org", "iranicaonline.org")  # one sentence or two per beat, each with its own picture

VOICE = (Path(__file__).parent / "voice.md").read_text(encoding="utf-8")
BANNED = re.findall(r"^- (.+)$", VOICE.split("## Words I never use")[1].split("##")[0], re.M)
# the hook formulas that suit a war story; the rest are for creators talking about their own channel
FORMULAS = ("the-statistic", "the-question", "contrarian-flip", "the-impossible-claim", "the-comparison",
            "the-mistake", "the-reveal", "the-superlative", "the-before-after", "the-warning", "the-direct-address")
HOOK_FLOOR = 55  # hookscore's WORKABLE; the old openings scored 34 ("A single act of violence shattered...")

OUTLINE = """Plan a {minutes} minute documentary: "{title}". It is built only from the research ledger below and
told as one story, not as a list of facts.

The voice, the viewer and the rules of this channel:
{voice}

The shape of the film:
- hook: the first 15 seconds. It confirms what the title promises in its first sentence, opens a question the
  viewer cannot close, and shows the answer exists. Write FIVE hooks, each on a different formula below, each 9 to
  24 words, each with only facts from the ledger.
- turn: one sentence, said right after the hook, of what this film is going to show. Not "in this video".
- chapters: {n}, with rising stakes. Each one is a single idea the story needs: what happened, why it mattered,
  and what it set up. Each ends on a question or a turn that the next chapter answers.
- payoff: how the last chapter answers the hook's question, plainly.
- close: one ask to the viewer, one sentence. Only one.

Give every chapter the numbers of the ledger claims it tells, usually 12 to 30. A claim belongs to ONE chapter
only. When several claims tell the same fact, list only the best sourced one: a fact is told once in the film.
Leave out claims the story does not need.{thin}

HOOK FORMULAS
{formulas}

Return JSON: {{"title": "clickable and true, under 70 characters", "thumb": "3 to 5 words",
"question": "the question the hook opens", "hooks": [{{"formula": "...", "text": "..."}}],
"turn": "...", "payoff": "...", "close": "...",
"chapters": [{{"title": "...", "card": "2 to 4 words", "idea": "the one idea of this chapter",
"brief": "what happens in it and the question it ends on", "claims": [1, 2, 3]}}]}}

LEDGER
{ledger}"""

HOOKS = """Five new hooks for the documentary "{title}". The question it opens: {question}
The best hook so far scored {score} of 100 and is weak on {weak}: {fix}.
{best}
Each hook 9 to 24 words, on a different formula below, confirming the title in its first sentence, with only
facts from these claims. Return JSON: {{"hooks": [{{"formula": "...", "text": "..."}}]}}

HOOK FORMULAS
{formulas}

CLAIMS
{claims}"""

CHAPTER = """You are writing chapter {i} of {n} of the documentary "{title}".
The whole film: {plan}
This chapter: {chapter}. Its one idea: {idea}. {brief}
The narration before this chapter ended with: {prev}

The voice and the rules of this channel (follow them over anything else):
{voice}

Write about {words} spoken words. Use only the claims below; add no fact, number, name or quote of your own.
Tell it as a story: one idea a paragraph, the event and then what it meant. Show the decision when there is one:
what was known, the choices, what each would cost, what was chosen and what it led to. Cause and effect, not a
list: every paragraph follows from the one before. Leave out a claim rather than say a thing twice.
- confirmed and reported claims: tell them as what happened, with no source named.
- alleged or disputed: tell it once, in one or two sentences, with both sides.
- unverified: only one popular source says it; leave it out unless the story cannot go on without it, and then
  say once that it is a story some tell.
- a claim marked with a Book: name the book once when you tell it ("Sahih al-Bukhari records"), with respect for
  the Prophet and his Companions. If its Note shows the scholars differ, give both views.
- name a historian (an Expert) only where the story rests on his word, at most once in the chapter.
{story}Never tell again what the film has already told (below). No headings, no lists, no greeting.
{extra}
After a sentence that rests on a claim, put its number in square brackets, like [12]. A blank line between
paragraphs.

ALREADY TOLD IN THE FILM
{told}

CLAIMS
{claims}"""

MORE = """This chapter has {have} words and needs about {words}. Write {gap} more words that go on from where it
ends, with claims from the list it has not used yet, the same rules and the same [number] marks. Nothing it or the
film has already told, said again in other words. Only the new text.
{story}

CHAPTER SO FAR
{text}

CLAIMS
{claims}"""

REWRITE = """Rewrite this chapter of the documentary "{title}" so it keeps every fact and every [number] mark once
and fixes these problems:
{problems}
Same voice and length, the story in the same order, no new fact. Only the chapter's text.

{voice}

CHAPTER
{text}"""


SHOTS = """Documentary "{title}"{about}. For each numbered beat of narration, describe the one picture on screen:
a realistic documentary photograph of exactly what that beat says, starting "Wide shot of" or "Close shot of":
the place, the people as adults with their clothes, the objects. Begin every prompt with the year and the place
(for example "636 CE, the plain of al-Qadisiyyah, Sasanian Persia:"), so the picture keeps to that time.
Everything in it must exist in that year and place: weapons, armour, clothes, buildings, animals. Nothing from a
later century (no firearms, no cannons, no top hats, no modern uniforms) and no generic stand-in (a treasure chest
for "wealth", a lone thinker for "strategy").
Literal, never a metaphor (no chess pieces, no animals, no children, no scales) and no text in the picture.
People who are real and living are shown from behind or far away, never as a recognisable face.
Return JSON: {{"prompts": ["...", "..."]}} with exactly {n} prompts.

{beats}"""


STORY = """Few sources about this subject were found, so the chapter may also tell what the traditional accounts of
{subject} say, beyond the claims (this goes before the rule to use only the claims). Every sentence that does not rest on a claim must say so in its own words, varied
from sentence to sentence: "the traditional accounts say", "as the old chronicles tell it, though no strong source
confirms it", "the story is told that", "no firm record of this has been found yet". Put [0] after it.
Name a book, a chronicler or a Muslim scholar only when a claim below names them (a Book or an Expert), and then say
the account is found in their writing. Never make up a book, a quote, a name or an exact number; where the accounts
give a number, say it is the number the accounts give.
"""

OPENING = ("Say once, early and plainly, that much of this story comes from traditional accounts and that strong "
           "sources for parts of it have not been found yet.")


def lines(claims, ids=None):
    return "\n".join(f"{c['id']}. ({c['status']}) {c['claim']}" + (f" [{c['date']}]" if c.get("date") else "")
                     + (f" Book: {', '.join(c['books'])}" if c.get("books") else "")
                     + (f" Experts: {', '.join(c['experts'][:3])}" if c.get("experts") else "")
                     + (f" Note: {c['note']}" if c.get("note") else "")
                     for c in claims if ids is None or c["id"] in ids)


sys.path.insert(0, str(Path(__file__).parent / "hooks"))
import hookscore  # noqa: E402  (yt-script's hook panel, MIT, Jake Schincariol)

RANK = {"confirmed": 0, "reported": 1, "alleged": 2, "disputed": 2, "unverified": 3}


COMMON = set("that this with from were was their they them then when which while after before into also been have had "
             "these those there where would could about under over being other some such only most more than what "
             "against upon".split())


def content(t):
    """The words that carry a sentence's fact, spelt one way: "al-Harith ibn 'Umayr" and "Al-Haarith ibn Umayr"
    meet, plurals meet their singular."""
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\b(al|ibn|bin|abu|el)-?\b", " ", t).replace("'", "").replace("-", "")
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]{4,}", t) if w not in COMMON}


def same(a, b):
    """Two sentences or claims tell the same fact: 4 of their fact words shared, and most of the shorter one's."""
    return len(a & b) >= 4 and len(a & b) >= 0.6 * min(len(a), len(b))


def sentences(t):
    return [x for x in re.split(r"(?<=[.!?])\s+", re.sub(r"\s*\[[\d,\s]+\]", "", t)) if x.strip()]


def distinct(claims):
    """One claim for each fact. The ledger keeps a fact once for every way a source words it (Mu'tah: the envoy's
    killing six times over), and the script told it six times; the best sourced wording stays."""
    keep = []
    for c in sorted(claims, key=lambda c: (RANK.get(c["status"], 3), -len(c.get("sources", [])))):
        w = content(c["claim"])
        if not any(same(w, k) for _, k in keep):
            keep.append((c, w))
    return sorted((c for c, _ in keep), key=lambda c: c["id"])


def formulas():
    hooks = json.loads((Path(__file__).parent / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    return "\n".join(f"- {h['name']}: {h['shape']} Example: {h['example']} Fails when: {h['fails_when']}"
                     for h in hooks if h["id"] in FORMULAS)


def hook(plan, claims):
    """The plan's five hooks scored by hookscore, the best kept; under WORKABLE, five more are written against its
    weakest part and the best of all ten wins."""
    tried = [h["text"] for h in plan.get("hooks", []) if h.get("text")]
    best = max(((hookscore.score(t), t) for t in tried), key=lambda x: x[0][1], default=None)
    if not best or best[0][1] < HOOK_FLOOR:
        parts = best[0][0] if best else {"CURIOSITY": 0}
        weak = min(parts, key=parts.get)
        got = writer.llm(HOOKS.format(title=plan["title"], question=plan.get("question", ""), score=best[0][1] if best else 0,
                                      weak=weak, fix=hookscore.FIX[weak], best=best[1] if best else "",
                                      formulas=formulas(), claims=lines(claims)), as_json=True, temp=0.7)
        tried += [h["text"] for h in got.get("hooks", []) if h.get("text")]
        best = max(((hookscore.score(t), t) for t in tried), key=lambda x: x[0][1], default=None)
    if not best:
        return {}
    (parts, score, formula, _), text = best
    return {"text": text, "score": score, "formula": formula, "parts": parts}


def problems(text, before):
    """What the channel's voice forbids in a chapter: a banned phrase, a sentence that tells again what the film
    already told, three sentences that open on the same two words."""
    out = [f'"{b}" is used {n} times: say it another way or cut it' for b in BANNED
           if (n := len(re.findall(rf"\b{re.escape(b)}\b", text, re.I)))]
    seen = [content(x) for x in sentences(before)]
    for x in sentences(text):
        w = content(x)
        if any(same(w, k) for k in seen):
            out.append(f'this tells again what the film already told, cut or merge it: "{x}"')
        seen.append(w)
    starts = {}
    for x in sentences(text):
        k = " ".join(x.split()[:2]).lower()
        starts[k] = starts.get(k, 0) + 1
    return out + [f'{n} sentences open with "{k}"' for k, n in starts.items() if n >= 3]


def script(title, minutes, claims, sources, folder, story=False):
    """script.md in the History Studio format, from the ledger; story=True when few sources are about the subject."""
    parts = folder / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    sure = [c for c in claims if c["status"] != "unverified"]
    claims = distinct(sure if len(sure) >= 150 else claims)  # a thin ledger keeps them, marked unverified
    f = parts / "outline.json"
    n = max(5, round(minutes / 4))
    if not f.exists():
        writer.say(f"planning {n} chapters")
        thin = ("\nThe ledger is thin: plan the chapters from the traditional accounts of the event as well; a chapter "
                "may have few claims or none.") if story else ""
        f.write_text(json.dumps(writer.llm(OUTLINE.format(minutes=minutes, title=title, n=n, ledger=lines(claims), thin=thin,
                                                          voice=VOICE, formulas=formulas()),
                                           as_json=True, temp=0.6, role="write"), ensure_ascii=False, indent=1), encoding="utf-8")
    plan = json.loads(f.read_text(encoding="utf-8"))
    chapters = plan["chapters"]
    f = parts / "hook.json"
    if not f.exists():
        f.write_text(json.dumps(hook(plan, claims), ensure_ascii=False, indent=1), encoding="utf-8")
    opening = json.loads(f.read_text(encoding="utf-8"))
    if opening:
        writer.say(f"hook {opening['score']}/100 ({hookscore.band(opening['score'])}, {opening['formula']}): {opening['text']}")
    words = minutes * SPOKEN // len(chapters)
    by_id = {c["id"]: c for c in claims}
    # only pages from an edited reference, a university, a museum or a Sunni hadith site go on screen as proof
    shot_of = {s["id"]: s for s in sources if s.get("shot") and research.trusted(s["url"])}
    summary = " | ".join(f"{i}. {c['title']}" for i, c in enumerate(chapters, 1))
    told = STORY.format(subject=os.getenv("DOC_SUBJECT") or title) if story else ""
    prev, used, cards, film, cited_so_far, check = "(this is the opening)", set(), [], "", set(), []
    md = [f"# {plan['title']}", f"thumb: {plan['thumb']}", ""]
    for i, c in enumerate(chapters, 1):
        f = parts / f"ch{i:02d}.txt"
        own = lines(claims, set(c.get("claims", []))) or lines(claims)
        if not f.exists():
            writer.say(f"writing chapter {i} of {len(chapters)}")
            first = (f'Open with these exact words: "{opening["text"]}" ' if opening else
                     "Open on the most gripping true moment or the question, in the first two sentences. ")
            turn = f'Then say what the film will show: "{plan["turn"]}" ' if plan.get("turn") else ""
            extra = (first + turn + "Then start the story at once." + (f" {OPENING}" if story else "") if i == 1 else
                     f"This is the payoff: {plan.get('payoff', 'answer the question the film opened')} Answer "
                     f"{plan.get('question') or 'the question'} plainly and say that this is the answer. End with this "
                     f"one ask and nothing after it: {plan.get('close', 'ask the viewer one question to answer in the comments')}"
                     if i == len(chapters) else
                     "Open with a line that pulls the viewer on: a turn or a new question. End on the question this "
                     "chapter leaves open, which the next chapter answers.")
            text = writer.llm(CHAPTER.format(i=i, n=len(chapters), title=plan["title"], plan=summary, chapter=c["title"],
                                             idea=c.get("idea", c["title"]), brief=c.get("brief", ""), prev=prev,
                                             words=words, extra=extra, claims=own, story=told, voice=VOICE,
                                             told=lines(claims, cited_so_far) or "(nothing yet)"))
            for _ in range(2):  # a short chapter is the reason a "25 minute" video came out at 15
                have = len(re.sub(r"\[\d+\]", "", text).split())
                if have >= 0.9 * words:
                    break
                writer.say(f"chapter {i} has {have} of {words} words, asking for more")
                text += "\n\n" + writer.llm(MORE.format(have=have, words=words, gap=words - have, text=text,
                                                        claims=own, story=told))
            found = problems(text, film)
            if found:  # one rewrite, kept only when it is better and no shorter than it should be
                writer.say(f"chapter {i}: {len(found)} problems in the voice check, rewriting")
                again = writer.llm(REWRITE.format(title=plan["title"], problems="\n".join(f"- {x}" for x in found),
                                                  voice=VOICE, text=text))
                if len(problems(again, film)) < len(found) and len(again.split()) >= 0.85 * len(text.split()):
                    text = again
            f.write_text(text, encoding="utf-8")
        text = f.read_text(encoding="utf-8").strip()
        prev = re.sub(r"\[\d+\]", "", text)[-500:]
        check.append({"chapter": c["title"], "problems": problems(text, film)})
        film += "\n\n" + text
        cited_so_far |= {int(x) for group in re.findall(r"\[([\d,\s]+)\]", text) for x in group.split(",") if x.strip()}

        beats = [b for par in writer.beats(text, WORDS) for b in par]
        f = parts / f"shots{i:02d}.json"
        if not f.exists():
            writer.say(f"picture list for chapter {i} of {len(chapters)}")
            clean = [re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", b) for b in beats]
            about = f" (about: {os.environ['DOC_SUBJECT']})" if os.getenv("DOC_SUBJECT") else ""
            got = writer.llm(SHOTS.format(title=plan["title"], about=about, n=len(beats),
                                          beats="\n".join(f"{k}. {b}" for k, b in enumerate(clean, 1))),
                             as_json=True, temp=0.6, fast=True)["prompts"]
            f.write_text(json.dumps((got + [c["title"]] * len(beats))[:len(beats)], ensure_ascii=False), encoding="utf-8")
        pics = json.loads(f.read_text(encoding="utf-8"))

        md += [f"## {c['title']}", f"card: {c.get('card') or c['title']}", f"visuals: {c['title']}", ""]
        since = 9
        for beat, pic in zip(beats, pics):
            cited = [int(x) for group in re.findall(r"\[([\d,\s]+)\]", beat) for x in group.split(",") if x.strip()]
            # the article itself, for a beat that rests on one: each article once, with GAP beats between them
            src, cid = next(((shot_of[s], cid) for cid in cited for s in by_id.get(cid, {}).get("sources", [])
                             if s in shot_of and s not in used), (None, None))
            if src and since >= GAP and os.getenv("PICTURES_ONLY", "1") != "1":
                used.add(src["id"])
                cards.append((len(md), src, cid, by_id[cid].get("quotes", {}).get(str(src["id"]), "")))
                # the beat keeps its picture too: the page shows briefly, then the scene it speaks of
                # an encyclopedia's date is when its page was first made (Wikipedia showed 2002), so none is shown
                date = "" if any(r in src["site"] for r in REFERENCE) else src.get("published", "")
                pic, since = f"source: {src['shot']} | {src['site']} | {date} | {pic}", 0
            else:
                since += 1
            md += [f"> {pic}", re.sub(r"\s*\[[\d,\s]+\]", "", beat)]
        md.append("")
    marked = assets.quote_shots([(src, cid, q) for _, src, cid, q in cards], folder / "research" / "shots")
    for at, src, cid, _ in cards:  # the card shows the marked words where the page has them
        if (src["id"], cid) in marked:
            md[at] = md[at].replace(src["shot"], str(marked[(src["id"], cid)]))
    (folder / "script.md").write_text("\n".join(md), encoding="utf-8")
    (parts / "voice_check.json").write_text(json.dumps({"hook": opening, "chapters": check}, ensure_ascii=False, indent=1),
                                            encoding="utf-8")
    total = sum(len(l.split()) for l in md if l and not l.startswith(("#", ">", "card:", "visuals:", "thumb:")))
    print(f"  script: {total} words, about {total / SPOKEN:.1f} minutes, {len(used)} source screenshots in it, "
          f"hook {opening.get('score', '?')}/100, {sum(len(x['problems']) for x in check)} voice problems left"
          + (", told as traditional accounts (few sources)" if story else ""), flush=True)
    return folder / "script.md"
