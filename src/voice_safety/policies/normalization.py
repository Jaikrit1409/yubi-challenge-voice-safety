"""Bounded lexical normalization shared by policy configuration and evaluation."""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass

MAX_TURN_CHARS = 4096
_WORD = r"[^\W_]+(?:'[^\W_]+)*"
_TOKENS = re.compile(_WORD + r"""|["'.,!?;\n]""")
_WORDS = re.compile(_WORD)
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "«": '"', "»": '"'})
_BREAKS = frozenset((".", "!", "?", ";", "\n"))
_CONTRAST = frozenset(("but", "however", "whereas"))
REPORTED_WORDS = frozenset((
    "said", "says", "told", "asked", "asks", "quote", "quoted", "claims", "claimed", "reported",
    "wrote", "reads", "mentioned", "mentions", "described",
))
_UNSPLIT = (REPORTED_WORDS - {"quote"}) | {"if", "unless", "whether", "imagine", "assuming"}
_FIRST_PERSON = frozenset(("i", "we", "i'll", "we'll", "i'm", "we're", "i've", "we've"))


@dataclass(frozen=True, slots=True)
class Clause:
    tokens: tuple[str, ...]
    question: bool


@dataclass(frozen=True, slots=True)
class ParsedText:
    clauses: tuple[Clause, ...] = ()
    words: tuple[str, ...] = ()
    unfinished_quote: bool = False
    over_limit: bool = False


def _canonical(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold().translate(_QUOTES)
    return "".join(char for char in normalized if unicodedata.category(char) != "Cf")


def phrase_words(text: str) -> tuple[str, ...]:
    return tuple(_WORDS.findall(_canonical(text)))


def parse_text(text: str) -> ParsedText:
    if len(text) > MAX_TURN_CHARS:
        return ParsedText(over_limit=True)

    normalized = _canonical(text)
    clauses = []
    tokens: list[str] = []
    quote = None
    items = _TOKENS.findall(normalized)
    for index, token in enumerate(items):
        if quote:
            if token == quote:
                quote = None
            continue
        if token in ('"', "'"):
            quote = token
            tokens.append("<quote>")
        elif token in _BREAKS or token in _CONTRAST:
            if tokens:
                clauses.append(Clause(tuple(tokens), question=token == "?"))
                tokens.clear()
        elif (
            token == "and" and index > 0 and items[index - 1] == ","
            and index + 1 < len(items) and items[index + 1] in _FIRST_PERSON
            and tokens and not _UNSPLIT.intersection(tokens)
        ):
            # A first-person subject can begin a separate assertion.
            clauses.append(Clause(tuple(tokens), question=False))
            tokens.clear()
        elif token == ",":
            continue
        else:
            tokens.append(token)
    if tokens:
        clauses.append(Clause(tuple(tokens), question=False))
    return ParsedText(tuple(clauses), tuple(_WORDS.findall(normalized)), unfinished_quote=bool(quote))


def occurrences(
    tokens: tuple[str, ...], patterns: tuple[tuple[str, ...], ...]
) -> Iterator[tuple[int, int]]:
    for pattern in patterns:
        first = pattern[0]
        length = len(pattern)
        for start, token in enumerate(tokens):
            if token == first and (length == 1 or tokens[start:start + length] == pattern):
                yield start, start + length


def contains(tokens: tuple[str, ...], patterns: tuple[tuple[str, ...], ...]) -> bool:
    return next(occurrences(tokens, patterns), None) is not None
