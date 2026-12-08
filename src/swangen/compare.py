"""Compare two SWAN command files at three levels.

exact      byte for byte
spacing    identical once runs of spaces are collapsed (same words, numbers,
           spellings and comments; only column alignment differs)
commands   same commands once comments are dropped, numbers compared by value
           and keywords compared by SWAN's abbreviation rule (BREA = BREAKING)
"""
import difflib
import re

_TOKEN = re.compile(r"'[^']*'|[^\s,=]+")


def commands(text: str):
    out = []
    for line in text.splitlines():
        line = line.split("$", 1)[0].strip()   # '$' starts a comment
        if not line:
            continue
        toks = []
        for t in _TOKEN.findall(line):
            try:
                toks.append(float(t))
            except ValueError:
                toks.append(t if t.startswith("'") else t.upper())
        out.append(toks)
    return out


def _same_word(a, b):
    if a == b:
        return True
    if isinstance(a, float) or isinstance(b, float) or a.startswith("'"):
        return a == b
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 2 and long_.startswith(short)


def same_commands(a: str, b: str) -> bool:
    ca, cb = commands(a), commands(b)
    return len(ca) == len(cb) and all(
        len(x) == len(y) and all(_same_word(p, q) for p, q in zip(x, y))
        for x, y in zip(ca, cb))


def _squash(text):
    return [re.sub(r" +", " ", ln).rstrip() for ln in text.splitlines()]


def compare(generated: str, reference: str) -> dict:
    exact = generated == reference
    spacing = _squash(generated) == _squash(reference)
    diff = "" if spacing else "\n".join(difflib.unified_diff(
        _squash(reference), _squash(generated), "reference", "generated", lineterm=""))
    return {"exact": exact, "spacing": spacing,
            "semantic": same_commands(generated, reference), "diff": diff}
