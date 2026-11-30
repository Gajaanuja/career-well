"""Answers you gave yourself on application forms, remembered so the agent can reuse them.

- Saved when you fill in (or correct) a question in the browser window the agent opened.
- Short answers (Yes/No, options, short text) are reused for the same or a very similar question anywhere.
- Long free-text answers (e.g. "Why do you want to work here?") are only reused for the same company,
  but are shown to the AI as examples of how you answer.
"""
import json
import re
from datetime import date
from difflib import SequenceMatcher

FILE = "learned_answers.json"
MATCH_THRESHOLD = 0.88   # how similar two questions must be to reuse an answer
LONG_ANSWER = 120        # characters; longer answers are company-specific

# Questions the agent always fills from your profile/CV - never learned from the form.
SKIP = re.compile(
    r"^(first|last|full|preferred|legal)?\s*name\b|\bname\b.*\b(first|last|legal)|e-?mail|phone|mobile|"
    r"(linkedin|github|portfolio|website) (url|profile|link)|^(linkedin|github|portfolio|website)$|"
    r"resume|\bcv\b|cover letter|additional information|"
    r"type your response|^location|current location|city|address|zip|postal|salary|compensation", re.I)


def norm(label: str) -> str:
    s = re.sub(r"[✱*]|\(required\)|\(optional\)", " ", (label or "").lower())
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def load() -> list[dict]:
    try:
        with open(FILE) as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save(entries: list[dict]):
    with open(FILE, "w") as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)


# Words that can differ between two wordings of the same question.
FILLER = {"a", "an", "the", "or", "and", "any", "your", "you", "please", "do", "does", "have", "has", "currently",
          "on", "hands", "with", "in", "of", "to", "for", "this", "that", "role", "position", "job", "are", "is",
          "will", "would", "be", "if", "so", "yes", "no", "s", "i", "kindly", "select", "indicate", "confirm",
          "what", "which", "is", "provide", "enter", "share", "tell", "me", "my", "here", "below"}


def _similar(a: str, b: str) -> float:
    """1.0 = same question. Two wordings only match if they differ by filler words alone, so
    'work in the US?' never matches 'work in the UK?' and 'Splunk' never matches 'Sentinel'."""
    if a == b:
        return 1.0
    if (set(a.split()) ^ set(b.split())) - FILLER:
        return 0.0
    # Same important words: a match, unless the word order changed the meaning a lot.
    return max(SequenceMatcher(None, a, b).ratio(), MATCH_THRESHOLD if len(set(a.split()) - FILLER) >= 2 else 0)


def lookup(label: str, company: str = "", entries: list[dict] | None = None) -> dict | None:
    """Your saved answer for this (or a very similar) question, or None."""
    key = norm(label)
    if not key or SKIP.search(key):
        return None
    best, score = None, 0.0
    for e in entries if entries is not None else load():
        if len(str(e.get("answer", ""))) > LONG_ANSWER and (e.get("company") or "").lower() != (company or "").lower():
            continue  # long answers are written for one company
        s = _similar(key, e.get("key", ""))
        if s > score:
            best, score = e, s
    return best if best and score >= MATCH_THRESHOLD else None


def remember(label: str, answer: str, kind: str = "", company: str = "") -> bool:
    """Saves (or updates) your answer to a question. Returns True if something changed."""
    key, answer = norm(label), str(answer or "").strip()
    if not key or not answer or SKIP.search(key):
        return False
    entries = load()
    long_answer = len(answer) > LONG_ANSWER
    for e in entries:
        same_scope = not long_answer or (e.get("company") or "").lower() == (company or "").lower()
        if same_scope and _similar(key, e.get("key", "")) >= MATCH_THRESHOLD:
            if e.get("answer") == answer:
                return False
            e.update(answer=answer, question=label.strip()[:300], date=str(date.today()), kind=kind,
                     company=company if long_answer else e.get("company", ""))
            save(entries)
            return True
    entries.append({"question": label.strip()[:300], "key": key, "answer": answer, "kind": kind,
                    "company": company if long_answer else "", "date": str(date.today())})
    save(entries)
    return True


def examples_for_ai(limit: int = 30) -> str:
    """Your saved answers, as examples for the AI (most recent first)."""
    lines = []
    for e in reversed(load()[-limit:]):
        ans = str(e.get("answer", ""))
        lines.append(f'- Q: {e.get("question", "")[:200]}\n  A: {ans[:400]}'
                     + (f' (written for {e["company"]})' if e.get("company") else ""))
    return "\n".join(lines)
