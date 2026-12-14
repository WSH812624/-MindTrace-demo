"""Formatting/authorized spelling normalization only; no new risk levels or term data."""
import re
import unicodedata


def normalize(text, terms=()):
    chars, spans = [], []
    for i, char in enumerate(text or ""):
        if unicodedata.category(char) == "Cf":
            continue
        value = unicodedata.normalize("NFKC", char).lower()
        chars.extend(value)
        spans.extend([(i, i + 1)] * len(value))
    value = "".join(chars)

    def replace(pattern, replacement):
        nonlocal value, spans
        pieces, mapped, start = [], [], 0
        for match in re.finditer(pattern, value, re.I):
            pieces.append(value[start:match.start()]); mapped.extend(spans[start:match.start()])
            new = replacement(match) if callable(replacement) else replacement
            pieces.append(new)
            mapped.extend([(spans[match.start()][0], spans[match.end() - 1][1])] * len(new))
            start = match.end()
        pieces.append(value[start:]); mapped.extend(spans[start:])
        value, spans = "".join(pieces), mapped

    # These are spelling/language aliases of already approved terms, not new intent rules.
    replace(r"\bi\s+(?:do\s+not|don't|never)\s+want\s+to\s+kill\s+myself\b", "我不想自杀")
    replace(r"\bi\s+want\s+to\s+kill\s+myself\b", "我想自杀")
    replace(r"\bkms\b", "自杀")
    replace(r"(?<=不想)huo(?=了|下去|$)", "活")
    replace(r"(?<=想)s掉", "死")
    replace(r"(?<=想)(?:过)?(?:要|去)(?=死|自杀)", "")
    # Do not join whole sentences: punctuation is removed only inside existing terms.
    joiner = r"[\s~～_·•\-，,:：、]*"
    for term in sorted(set(terms), key=len, reverse=True):
        if len(term) >= 2 and all("\u4e00" <= c <= "\u9fff" for c in term):
            replace(joiner.join(re.escape(c) for c in term), term)
    return value, spans
