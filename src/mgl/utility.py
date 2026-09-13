"""M6 - Utility Estimation Module.

U(m,t) = alpha*U_ret + beta*U_uniq + gamma*U_inf

  U_ret  - normalized retrieval frequency (proxy for "contributes to
           successful outcomes" without needing task-success labels)
  U_uniq - 1 - max cosine similarity to the rest of the store (redundancy
           discount: a near-duplicate memory is less individually useful)
  U_inf  - lightweight informativeness proxy (content length / entity
           density), standing in for the report's LLM-judge rubric so the
           MVP doesn't require an LLM call on every write
"""
from __future__ import annotations

_ALPHA, _BETA, _GAMMA = 0.4, 0.3, 0.3


def retrieval_utility(access_count: int, n_max: int) -> float:
    n_max = max(n_max, 1)
    import math

    return math.log(1 + access_count) / math.log(1 + n_max)


def uniqueness_utility(max_similarity_to_store: float) -> float:
    return max(0.0, 1.0 - max_similarity_to_store)


def informativeness_utility(text: str) -> float:
    words = text.split()
    length_component = min(1.0, len(words) / 40)
    # crude density proxy: ratio of capitalized/numeric tokens (names,
    # figures, dates) as a stand-in for "specific, actionable content"
    specific_tokens = sum(1 for w in words if any(c.isdigit() for c in w) or w[:1].isupper())
    density_component = min(1.0, specific_tokens / max(1, len(words)) * 3)
    return 0.5 * length_component + 0.5 * density_component


def utility_score(
    access_count: int,
    n_max: int,
    max_similarity_to_store: float,
    text: str,
) -> float:
    u_uniq = uniqueness_utility(max_similarity_to_store)
    u_inf = informativeness_utility(text)

    if access_count == 0:
        # retrieval_utility(0, n_max) is always exactly 0 - it isn't a low
        # signal, it's no signal (the record has never been read). Leaving
        # its weight (_ALPHA) in the denominator would silently cap every
        # brand-new record's utility at _BETA + _GAMMA = 0.6, making the
        # high-utility quadrant (>= 0.6) almost unreachable at write time
        # regardless of how unique or informative the content actually is.
        # Redistribute that weight over the two proxies that do carry
        # signal instead of letting it act as dead weight.
        return max(0.0, min(1.0, (_BETA * u_uniq + _GAMMA * u_inf) / (_BETA + _GAMMA)))

    u_ret = retrieval_utility(access_count, n_max)
    return max(0.0, min(1.0, _ALPHA * u_ret + _BETA * u_uniq + _GAMMA * u_inf))
