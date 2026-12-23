"""How close the title and abstract of a search hit are to the ones a project took in, learned from its judged hits.

Responsibilities:
  - Score texts by a linear model that separates the accepted from the refused ones among them (`closeness`)

Design principles:
  - The method of active-learning screening tools such as ASReview, words and word pairs weighted by TF-IDF and a linear
    classifier, written with numpy, so that it brings no further package
  - Accepted and refused texts weigh the same in sum, whatever their numbers, since a project refuses far more than it takes
  - Deterministic: no random start, no sampling; the score orders texts and is no probability

This module does NOT:
  - Decide which texts are accepted or refused, or join the score with other signals (`sources_rank`)

Notes:
  A word is two or more letters, digits, hyphens or underscores after a first letter, in lower case; a word or pair counts
  when at least two texts and at most `_COMMON` of all hold it. A text's values are `(1 + ln count) * (ln((1 + n) / (1 + texts
  with it)) + 1)`, scaled to length 1. The model minimises half its squared length plus `_PENALTY` times the weighted
  squared hinge losses by `_STEPS` accelerated gradient steps, whose size follows from a bound on the curvature, so that
  they never overshoot.

"""

import math
import re
from collections import Counter
from collections.abc import Sequence
from itertools import pairwise

import numpy as np
from numpy.typing import NDArray

_WORD = re.compile(r"[^\W\d_][\w-]+")
_COMMON = 0.95  # a word more texts than this share hold says nothing
_PENALTY = 0.11  # as in the default model of ASReview 3
_STEPS = 300

type _Floats = NDArray[np.float64]
type _Entries = tuple[NDArray[np.int64], NDArray[np.int64], _Floats]  # row, column and value of every entry


def _entries(texts: Sequence[str]) -> tuple[_Entries, int]:
    """Return the values of the texts as entries by row and column, and the number of columns (module Notes)."""
    counts: list[Counter[str]] = []
    for text in texts:
        words = _WORD.findall(text.lower())
        counts.append(Counter(words) + Counter(f"{first} {second}" for first, second in pairwise(words)))
    spread = Counter(word for count in counts for word in count)
    kept = sorted(word for word, number in spread.items() if 1 < number <= _COMMON * len(texts))
    column = {word: index for index, word in enumerate(kept)}
    weight = [math.log((1 + len(texts)) / (1 + spread[word])) + 1 for word in kept]
    rows, columns, values = [], [], []
    for row, count in enumerate(counts):
        held = [(column[word], number) for word, number in count.items() if word in column]
        raw = [(1 + math.log(number)) * weight[index] for index, number in held]
        length = math.sqrt(sum(value * value for value in raw)) or 1.0
        rows += [row] * len(held)
        columns += [index for index, _ in held]
        values += [value / length for value in raw]
    return (np.array(rows, dtype=np.int64), np.array(columns, dtype=np.int64), np.array(values, dtype=np.float64)), len(kept)


def _learned(entries: _Entries, size: int, sign: _Floats, share: _Floats) -> _Floats:
    """Return the model's weight of each column from the judged rows: `sign` 1 or -1, 0 for a row not judged, and each row's `share` of the loss."""
    rows, columns, values = entries
    judged = sign[rows] != 0
    rows, columns, values = rows[judged], columns[judged], values[judged]
    weights, moved, bias, bias_moved = np.zeros(size), np.zeros(size), 0.0, 0.0
    step = 1 / (1 + 4 * _PENALTY * float(share.sum()))  # a row's squared length with the bias is 2, which bounds the curvature
    for turn in range(_STEPS):
        pace = turn / (turn + 3)
        ahead, bias_ahead = weights + pace * moved, bias + pace * bias_moved
        reached = np.bincount(rows, ahead[columns] * values, minlength=len(sign)) + bias_ahead
        slope = -2 * _PENALTY * share * sign * np.maximum(0.0, 1 - sign * reached)
        after = ahead - step * (ahead + np.bincount(columns, slope[rows] * values, minlength=size))
        bias_after = bias_ahead - step * float(slope.sum())
        weights, moved, bias, bias_moved = after, after - weights, bias_after, bias_after - bias
    return weights


def closeness(texts: Sequence[str], accepted: Sequence[int], refused: Sequence[int]) -> list[float]:
    """Return a score per text, higher for one closer to the accepted than to the refused ones.

    Parameters
    ----------
    texts : Sequence[str]
        All texts, the judged ones among them.
    accepted, refused : Sequence[int]
        The positions of the judged texts, at least one of each and none in both.

    Returns
    -------
    list[float]
        The scores in the order of the texts, rounded so that equal texts share theirs.

    """
    entries, size = _entries(texts)
    sign, share = np.zeros(len(texts)), np.zeros(len(texts))
    sign[list(accepted)], sign[list(refused)] = 1.0, -1.0
    share[list(accepted)], share[list(refused)] = len(refused) / len(accepted), 1.0
    weights = _learned(entries, size, sign, share)
    rows, columns, values = entries
    scores = np.bincount(rows, weights[columns] * values, minlength=len(texts))
    return [round(float(score), 9) for score in scores]
