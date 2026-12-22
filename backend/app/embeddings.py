import logging
from functools import lru_cache
from math import isfinite, sqrt

import httpx

MODEL = "all-minilm"
BATCH_SIZE = 32
MIN_SIMILARITY = 0.30
RANK_OFFSET = 60
logger = logging.getLogger(__name__)


def embed(client, texts):
    response = client.post("http://127.0.0.1:11434/api/embed", json={
        "model": MODEL, "input": texts, "options": {"num_gpu": 0},
    })
    response.raise_for_status()
    vectors = response.json()["embeddings"]
    if len(vectors) != len(texts):
        raise ValueError("Unexpected embedding count")
    normalized = []
    for vector in vectors:
        norm = sqrt(sum(x * x for x in vector))
        if not norm or not isfinite(norm):
            raise ValueError("Invalid embedding")
        normalized.append(tuple(x / norm for x in vector))
    return tuple(normalized)


@lru_cache(maxsize=4)
def passage_vectors(texts):
    # Cache a document's vectors on first search. The text tuple is the cache key.
    with httpx.Client(trust_env=False, timeout=httpx.Timeout(60, connect=3)) as client:
        return tuple(
            vector
            for start in range(0, len(texts), BATCH_SIZE)
            for vector in embed(client, texts[start:start + BATCH_SIZE])
        )


def semantic_matches(question, passages, limit):
    if not passages:
        return []
    try:
        with httpx.Client(trust_env=False, timeout=httpx.Timeout(60, connect=3)) as client:
            query, = embed(client, [question])
        vectors = passage_vectors(tuple(p["text"] for p in passages))
        scored = [
            (sum(a * b for a, b in zip(query, vector, strict=True)), index)
            for index, vector in enumerate(vectors)
        ]
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        logger.warning("Local embeddings unavailable (%s); using BM25", type(exc).__name__)
        return []
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [{**passages[index], "cosine": score} for score, index in scored[:limit] if score >= MIN_SIMILARITY]


def fuse_rankings(keyword, semantic, limit):
    scores = {}
    by_id = {}
    # Rank positions are comparable even though BM25 and cosine scores differ.
    for weight, ranking in ((1.2, keyword), (1.0, semantic)):
        for rank, passage in enumerate(ranking, 1):
            key = (passage["section_id"], passage["passage_index"])
            by_id[key] = passage
            scores[key] = scores.get(key, 0) + weight / (RANK_OFFSET + rank)
    return [by_id[key] for key in sorted(scores, key=scores.get, reverse=True)[:limit]]
