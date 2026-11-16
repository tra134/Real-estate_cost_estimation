"""A small BM25 index over folded Vietnamese text (unigrams + bigrams), stdlib only."""

import math
import re
from collections import Counter

from dnprice.parse.common import fold

K1 = 1.5
B = 0.75
_NON_WORD = re.compile(r"[^a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Folded word tokens plus adjacent-word bigrams ("gan bien" -> gan, bien, gan_bien)."""
    words = [w for w in _NON_WORD.split(fold(text)) if w]
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:], strict=False)]


class BM25:
    def __init__(self, texts: list[str]) -> None:
        self._tf = [Counter(tokenize(t)) for t in texts]
        self._len = [sum(c.values()) for c in self._tf]
        self._avg = (sum(self._len) / len(self._len)) if self._len else 0.0
        df: Counter[str] = Counter()
        for c in self._tf:
            df.update(c.keys())
        n = len(texts)
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def score(self, query: str, index: int) -> float:
        tf, dl = self._tf[index], self._len[index]
        total = 0.0
        for term in set(tokenize(query)):
            f = tf.get(term, 0)
            if not f:
                continue
            norm = f + K1 * (1 - B + B * dl / self._avg) if self._avg else f
            total += self._idf[term] * f * (K1 + 1) / norm
        return total
