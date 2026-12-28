"""Name normalisation and conservative similarity for player identity matching."""

import re
import unicodedata
from difflib import SequenceMatcher

_PUNCT = re.compile(r"[.\-'’`]")
_SPACE = re.compile(r"\s+")
_TRADE_MARK = re.compile(r"\(\s*T\s*\)\s*$")


def strip_trade_marker(name: str) -> tuple[str, bool]:
    """'Sanju Samson (T)' -> ('Sanju Samson', True). The marker means traded in."""
    cleaned = _TRADE_MARK.sub("", name).strip()
    return cleaned, cleaned != name.strip()


def clean_display_name(name: str) -> str:
    return _SPACE.sub(" ", name.replace("\u00a0", " ")).strip()


def normalize_name(name: str) -> str:
    """Lower-case ASCII form used for matching only. Never shown to users."""
    decomposed = unicodedata.normalize("NFKD", name)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    no_punct = _PUNCT.sub(" ", ascii_only.lower())
    return _SPACE.sub(" ", no_punct).strip()


def similarity(a: str, b: str) -> float:
    return round(SequenceMatcher(None, normalize_name(a), normalize_name(b)).ratio(), 4)


def is_possible_same_person(a: str, b: str, threshold: float = 0.86) -> tuple[bool, float, str]:
    """Flag-only heuristic. A True result creates a review flag, never a merge."""
    na, nb = normalize_name(a), normalize_name(b)
    if na == nb:
        return True, 1.0, "NAME_EXACT"
    score = similarity(a, b)
    if score >= threshold:
        return True, score, "NAME_SIMILAR"
    ta, tb = na.split(), nb.split()
    if len(ta) >= 2 and len(tb) >= 2 and ta[-1] == tb[-1] and ta[0] == tb[0]:
        return True, max(score, 0.8), "FIRST_LAST_MATCH"
    return False, score, ""
