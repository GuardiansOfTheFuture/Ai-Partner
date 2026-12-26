"""Bounded lexical reranking of vector candidates. No embedding or network side effects."""
from collections import Counter
from dataclasses import dataclass
from math import log
import re
import unicodedata


def terms(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]+", unicodedata.normalize("NFKC", text).casefold())
    return [term for word in words for term in (
        [word] if word.isascii() or len(word) == 1
        else [word[i:i + 2] for i in range(len(word) - 1)]
    )]


@dataclass(frozen=True)
class Passage:
    source: str
    text: str


def rerank(query: str, candidates: list[Passage], limit: int = 3) -> list[Passage]:
    """Fuse Chroma's nearest-first order with candidate-local BM25 using RRF."""
    unique = {}
    for passage in candidates:
        key = " ".join(passage.text.split())
        if key:
            unique.setdefault(key, passage)
    docs = list(unique.values())
    if not docs or limit < 1:
        return []
    counts = [Counter(terms(doc.text)) for doc in docs]
    df = Counter(term for row in counts for term in row)
    mean = sum(row.total() for row in counts) / len(docs) or 1
    weights = {t: log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5))
               for t in sorted(set(terms(query))) if df[t]}
    scores = []
    for row in counts:
        norm = 1.2 * (0.25 + 0.75 * row.total() / mean)
        scores.append(sum(w * 2.2 * row[t] / (row[t] + norm) for t, w in weights.items()))
    lexical = sorted(range(len(docs)), key=lambda i: -scores[i])
    # A non-match receives no lexical vote. Stable ties retain vector order.
    bonus = {idx: 1 / (10 + rank) for rank, idx in enumerate(lexical, 1) if scores[idx] > 0}
    ranked = sorted(range(len(docs)), key=lambda i: -(1 / (11 + i) + bonus.get(i, 0)))
    return [docs[i] for i in ranked[:limit]]


def pack(passages: list[Passage], budget: int = 2400) -> str:
    """Charge separators and source tags to the same character budget."""
    result = ""
    for item in passages:
        label = re.sub(r"[\r\n\[\]]", "_", item.source)[:80]
        prefix = ("\n\n" if result else "") + f"[{label}]\n"
        room = min(800, budget - len(result) - len(prefix))
        if room < 1:
            break
        result += prefix + item.text[:room]
    return result
