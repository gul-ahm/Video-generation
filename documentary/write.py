"""The script of a documentary, written only from the claims ledger, and its picture list.

Every chapter is given the claims it may use, with their status: a "confirmed" claim is told as fact, a "reported"
one names who reported it, an "alleged" or "disputed" one is told as an allegation with both sides. "Unverified"
claims (one popular site, no historian behind them) are left out, so legends copied from blog to blog stay out. The length is
held to the voice's real pace (188 words a minute): a chapter that comes back short is sent back for more.
Pictures are literal: a beat that rests on an article shows that article's screenshot, with the very words the
narration rests on marked in yellow when they can be found on the page; the others get a realistic scene of what the
sentence says (no metaphors, no children, no animals the story does not have). A religious claim names its Sunni
book when it is told.
Story mode (few sources about the subject): beyond the claims the script may tell what the traditional accounts say.
The film says so once at its start; after that only a doubtful number or a contested account gets a short hedge. A
book or a scholar is named only when the claims name them; none is ever made up.
The short format (8 minutes, YouTube analytics of December 2026: the 6 minute film was watched 30%, the 25 minute
ones 1 to 3.5%): four chapters, the danger, the commander's dilemma, the turning point, the outcome; an opening that
gives the odds, the question and a hint of the twist in its first seconds; no website named aloud and no sentence said
twice (a repeat check sends a chapter back once).
"""
import json
import os
import re

import assets
import research
import writer

SPOKEN = 188
# beats between two article screenshots; at 1 nearly every other beat was a page and half the film was screenshots
GAP = int(os.getenv("DOC_SOURCE_GAP", "4"))
WORDS = int(os.getenv("WORDS_PER_BEAT", "22"))
REFERENCE = ("wikipedia.org", "wikisource.org", "britannica.com", "worldhistory.org", "iranicaonline.org")  # one sentence or two per beat, each with its own picture

TITLE_RULES = """The title makes a viewer need to click and is true. Lead with the clash in numbers when the ledger has
both sides ("40,000 vs 150,000: The Six Day Battle That Broke Rome"), else with the stakes or the turning point
("The Night Attack That Ended Roman Africa"). Under 60 characters. No year at the start, no "Documentary", no word in
all capitals, no promise the film does not keep."""

OUTLINE = """Plan a {minutes} minute documentary: "{title}", built only from the research ledger below.
Tell it as one story in {n} chapters, cut like a war film:
1. The moment of danger: open in the middle of the action, with the odds in numbers and the question the film answers.
2. The commander's dilemma: who faces whom, what each side wants, why it looks hopeless for one of them.
3. The turning point: the decision, trick or mistake that changes everything, step by step.
4. The outcome: who won, the cost, what it changed; it answers the opening question.
(With more chapters the turning point gets the extra ones; with three, the first two are one.)
Give every chapter the numbers of the ledger claims that belong to it, usually 20 to 50.{thin}
{title_rules}
Return JSON: {{"title": "...", "thumb": "3 to 5 words", "question": "the one question the film answers",
"twist": "a surprising true detail from the ledger that the film keeps for its last chapter",
"chapters": [{{"title": "...", "card": "2 to 4 words", "brief": "what this chapter covers and how it ends",
"claims": [1, 2, 3]}}]}}

LEDGER
{ledger}"""

CHAPTER = """You are writing chapter {i} of {n} of the documentary "{title}".
All chapters: {plan}
This chapter: {chapter}. {brief}
The narration before this chapter ended with: {prev}

Write about {words} spoken words. Use only the claims below; add no fact, number, name or quote of your own.
Pick the strongest of them: details, numbers and names over general lines, claims confirmed by several sources first.
- confirmed: tell it as fact.
- reported: tell it as the chronicle or historian who records it, only where that adds weight ("al-Tabari records",
  "historians estimate"). Never name a website aloud: no Wikipedia, no Britannica, no "sources say".
- alleged or disputed: give both versions once, plainly ("the chronicles give 12,000; historians think far fewer").
- unverified: leave it out.
- a claim marked with a Book: name the book when you tell it ("according to Sahih al-Bukhari", "Ibn Kathir
  writes in al-Bidaya"), with respect for the Prophet and his Companions. If it also has Experts, say that
  historians agree; if its Note shows they differ, give both views.
- a claim marked with Experts may name them ("historian Steven Runciman writes", "Britannica notes").
{story}Every sentence moves the story on: an action, a decision, a number, a consequence. Never say a sentence, a fact
or a phrase twice, in this chapter or after the chapters before; no filler and no summing up of what was just said.
Plain spoken English, short sentences, present tension, no headings, no lists, no "in this video", no greeting.
{extra}
After a sentence that rests on a claim, put its number in square brackets, like [12]. One paragraph per idea,
a blank line between paragraphs.

CLAIMS
{claims}"""

MORE = """This chapter has {have} words and needs about {words}. Write {gap} more words that continue it, using
claims from the list that it has not used yet, with the same rules and the same [number] marks. Only new events,
numbers and details: never restate what the chapter already says. Only the new text.
{story}

CHAPTER SO FAR
{text}

CLAIMS
{claims}"""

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
{subject} say, beyond the claims (this goes before the rule to use only the claims). Tell them plainly as the story:
the film says once, at its start, that parts of it come from traditional accounts. After that a short hedge goes only
where the accounts disagree or a number is doubtful ("the chronicles give 12,000, a number historians doubt"), at most
once a chapter and never as a formula. Put [0] after a sentence that rests on no claim.
Name a book, a chronicler or a Muslim scholar only when a claim below names them (a Book or an Expert), and then say
the account is found in their writing. Never make up a book, a quote, a name or an exact number; where the accounts
give a number, say it is the number the accounts give.
"""

HOOK = ("This opening decides whether a viewer stays to the end. Its first sentence drops them into the most dramatic "
        "true moment: the place, the sound, the danger. By the third sentence give the odds in numbers and what is at "
        "stake. Then ask the question the film answers ({question}) and promise the answer is coming, and hint at the "
        "twist ({twist}) without telling it. No background and no lesson of dates in the first 140 words. End the "
        "chapter on a cliffhanger.")

OPENING = ("Say once, early and plainly, that much of this story comes from traditional accounts and that strong "
           "sources for parts of it have not been found yet.")


REWRITE = """Rewrite this chapter of the documentary "{title}" so that it says each thing once. Found: {problems}.
Keep its facts, numbers and [number] marks, about {words} words, plain spoken English, no website named aloud.
Only the chapter.

CHAPTER
{text}"""

BANNED = ("according to wikipedia", "wikipedia", "britannica", "some accounts claim", "sources say", "in this video")


def sentences(text):
    return [x for x in (re.sub(r"\[\d+(?:,\s*\d+)*\]|[^a-z0-9 ]", "", t.lower()).strip()
                        for t in re.split(r"(?<=[.!?])\s+", text)) if len(x.split()) >= 4]


def repeats(text, said=""):
    """What a chapter says twice: a sentence already said (in it or in the chapters before), a banned phrase, or the
    same five words three times over (the 25 minute films said "some accounts claim" four times in a row)."""
    mine, before = sentences(text), set(sentences(said))
    found = [f'"{x[:60]}" twice' for k, x in enumerate(mine) if x in before or x in mine[:k]]
    low = " ".join(mine)
    found += [f'"{b}" said aloud' for b in BANNED if b in low]
    words = low.split()
    grams = {}
    for k in range(len(words) - 4):
        g = " ".join(words[k:k + 5])
        grams[g] = grams.get(g, 0) + 1
    found += [f'"{g}" {n} times' for g, n in grams.items() if n >= 3]
    return found


def lines(claims, ids=None):
    return "\n".join(f"{c['id']}. ({c['status']}) {c['claim']}" + (f" [{c['date']}]" if c.get("date") else "")
                     + (f" Book: {', '.join(c['books'])}" if c.get("books") else "")
                     + (f" Experts: {', '.join(c['experts'][:3])}" if c.get("experts") else "")
                     + (f" Note: {c['note']}" if c.get("note") else "")
                     for c in claims if ids is None or c["id"] in ids)


def script(title, minutes, claims, sources, folder, story=False):
    """script.md in the History Studio format, from the ledger; story=True when few sources are about the subject."""
    parts = folder / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    sure = [c for c in claims if c["status"] != "unverified"]
    claims = sure if len(sure) >= 150 else claims  # a thin ledger keeps them, marked unverified
    f = parts / "outline.json"
    n = max(3, min(6, round(minutes / 2)))  # 8 minutes: four chapters of two
    if not f.exists():
        writer.say(f"planning {n} chapters")
        thin = ("\nThe ledger is thin: plan the chapters from the traditional accounts of the event as well; a chapter "
                "may have few claims or none.") if story else ""
        f.write_text(json.dumps(writer.llm(OUTLINE.format(minutes=minutes, title=title, n=n, ledger=lines(claims), thin=thin,
                                                          title_rules=TITLE_RULES),
                                           as_json=True, temp=0.6, role="write"), ensure_ascii=False, indent=1), encoding="utf-8")
    plan = json.loads(f.read_text(encoding="utf-8"))
    chapters = plan["chapters"]
    words = minutes * SPOKEN // len(chapters)
    by_id = {c["id"]: c for c in claims}
    # only pages from an edited reference, a university, a museum or a Sunni hadith site go on screen as proof
    shot_of = {s["id"]: s for s in sources if s.get("shot") and research.trusted(s["url"])}
    summary = " | ".join(f"{i}. {c['title']}" for i, c in enumerate(chapters, 1))
    told = STORY.format(subject=os.getenv("DOC_SUBJECT") or title) if story else ""
    prev, said, used, cards = "(this is the opening)", "", set(), []
    question, twist = plan.get("question", ""), plan.get("twist", "")
    md = [f"# {plan['title']}", f"thumb: {plan['thumb']}", ""]
    for i, c in enumerate(chapters, 1):
        f = parts / f"ch{i:02d}.txt"
        own = lines(claims, set(c.get("claims", []))) or lines(claims)
        if not f.exists():
            writer.say(f"writing chapter {i} of {len(chapters)}")
            extra = (HOOK.format(question=question, twist=twist) + (f" {OPENING}" if story else "") if i == 1 else
                     f"Reveal the twist ({twist}) and answer the opening question ({question}); end on what this "
                     "changed in history, in one strong last line." if i == len(chapters)
                     else "End on a cliffhanger that makes the next chapter necessary.")
            text = writer.llm(CHAPTER.format(i=i, n=len(chapters), title=plan["title"], plan=summary, chapter=c["title"],
                                             brief=c.get("brief", ""), prev=prev, words=words, extra=extra, claims=own, story=told))
            for _ in range(1):  # a chapter well short asks once; filling it up was what made the films repeat
                have = len(re.sub(r"\[\d+\]", "", text).split())
                if have >= 0.75 * words:
                    break
                writer.say(f"chapter {i} has {have} of {words} words, asking for more")
                text += "\n\n" + writer.llm(MORE.format(have=have, words=words, gap=words - have, text=text,
                                                        claims=own + "\n" + lines(claims), story=told))
            problems = repeats(text, said)
            if problems:
                writer.say(f"chapter {i} says things twice ({len(problems)}), written again")
                text = writer.llm(REWRITE.format(title=plan["title"], problems="; ".join(problems[:8]), words=words,
                                                 text=text))
            f.write_text(text, encoding="utf-8")
        text = f.read_text(encoding="utf-8").strip()
        said += "\n" + text
        prev = re.sub(r"\[\d+\]", "", text)[-500:]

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
            if src and since >= GAP:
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
    total = sum(len(l.split()) for l in md if l and not l.startswith(("#", ">", "card:", "visuals:", "thumb:")))
    print(f"  script: {total} words, about {total / SPOKEN:.1f} minutes, {len(used)} source screenshots in it"
          + (", told as traditional accounts (few sources)" if story else ""), flush=True)
    return folder / "script.md"
