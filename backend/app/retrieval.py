import re
import sqlite3
from contextlib import closing
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app import database
from app.auth import current_user, owned_document
from app.embeddings import fuse_rankings, semantic_matches

router = APIRouter()
STOP_WORDS = set("a an the is are was were what which how why when where who do does did of to in on at for and or with it this that am i we".split())
SOFT_TERMS = set("use uses used using tell show explain describe give".split())
SOFT_BONUS_LIMIT = 0.10


# Fix common search-term typos while preserving the rest of the question.
SEARCH_SPELLINGS = {
    "seach": "search", "seaching": "searching",
    "retrival": "retrieval", "retirval": "retrieval",
}


def normalize_question(question):
    return re.sub(r"\w+", lambda match: SEARCH_SPELLINGS.get(
        match.group().casefold(), match.group()
    ), question)


def one_edit(word, candidate):
    """One insertion, deletion, replacement, or adjacent swap."""
    if len(word) > len(candidate):
        return one_edit(candidate, word)
    if len(candidate) - len(word) > 1 or word == candidate:
        return False
    first = next((i for i, pair in enumerate(zip(word, candidate)) if pair[0] != pair[1]), len(word))
    if len(word) < len(candidate):
        return word[first:] == candidate[first + 1:]
    return (
        word[first + 1:] == candidate[first + 1:]
        or (word[first:first + 2] == candidate[first:first + 2][::-1]
            and word[first + 2:] == candidate[first + 2:])
    )


def correct_document_typos(document_id, question):
    """Resolve unambiguous, near spellings using only the selected document."""
    question = normalize_question(question)
    words = set(re.findall(r"[^\W_]+", question.casefold()))
    topics = words - STOP_WORDS - SOFT_TERMS - {"code", "snippet", "python", "implementation"}
    eligible = {w for w in topics if w.isascii() and w.isalpha() and 5 <= len(w) <= 24}
    if not eligible:
        return question

    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        rows = db.execute("SELECT text FROM chunks WHERE document_id = ?", (document_id,))
        lines = [
            set(re.findall(r"[^\W_]+", line.casefold()))
            for (text,) in rows for line in text.splitlines()
        ]
    vocabulary = set().union(*lines) if lines else set()
    missing = eligible - vocabulary
    if not missing:
        return question

    known_topics = topics & vocabulary
    corrections = {}
    for word in missing:
        candidates = {w for w in vocabulary if w.isascii() and w.isalpha() and one_edit(word, w)}
        # Preserve valid changes in tense, e.g. moved vs moves.
        if word.endswith("ed") and word[:-1] + "s" in candidates:
            continue
        if known_topics:
            candidates = {
                candidate for line in lines if line & known_topics for candidate in line & candidates
            }
        if len(candidates) == 1:
            corrections[word] = next(iter(candidates))
    return re.sub(r"[^\W_]+", lambda m: corrections.get(m.group().casefold(), m.group()), question)


PROJECT_REFERENCE = re.compile(r"\bproject\s*(\d+)\b", re.I)
SECTION_BOUNDARY = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]+)?(?:"
    r"project[ \t]+(?P<number>\d+)\b"
    r"(?:[ \t]*[:.\-–—][^\n]*|[ \t]+(?-i:[A-Z])[^\n]*|[ \t]*\r?)"
    r"|(?:how the .* complement each other|tips to .*|next steps?|appendix|references)[ \t]*)$",
    re.I | re.M,
)


def scope_project(passages, sections, number):
    """Keep original passage excerpts that overlap the requested project section."""
    if not any(
        heading.group("number") for section in sections
        for heading in SECTION_BOUNDARY.finditer(section["text"])
    ):
        return passages

    ranges = {}
    active = None
    for section in sections:
        text = section["text"]
        start = 0
        spans = []
        for heading in SECTION_BOUNDARY.finditer(text):
            if active == number:
                spans.append((start, heading.start()))
            active = heading.group("number")
            start = heading.start()
        if active == number:
            spans.append((start, len(text)))
        ranges[section["id"]] = (text, spans)

    scoped = []
    offsets = {}
    for passage in passages:
        section_id = passage["section_id"]
        text, spans = ranges[section_id]
        excerpt = passage["text"]
        start = text.find(excerpt, offsets.get(section_id, 0))
        if start < 0:
            continue
        offsets[section_id] = start + 1
        end = start + len(excerpt)
        for low, high in spans:
            if low < end and high > start:
                scoped.append({**passage, "text": text[max(low, start):min(high, end)].strip()})
    return scoped


RERANK_WINDOW = 24
MAX_RANK_BOOST = 3
SEARCH_TERMS = {"search", "searches", "searching", "retrieve", "retrieves", "retrieving", "retrieval"}


def rerank_candidates(ranked, question):
    """Favor chunks that address several query terms close together."""
    query = PROJECT_REFERENCE.sub(" ", question.casefold())
    terms = set(re.findall(r"[^\W_]+", query)) - STOP_WORDS - SOFT_TERMS
    if len(terms) < 2:
        return ranked

    # Treat related search words as one concept rather than counting them twice.
    if terms & SEARCH_TERMS:
        terms = (terms - SEARCH_TERMS) | {"search"}

    def score(item):
        rank, passage = item
        words = re.findall(r"[^\W_]+", passage["text"].casefold())
        words = ["search" if word in SEARCH_TERMS else word for word in words]
        nearby = max((
            len(terms.intersection(words[start:start + RERANK_WINDOW]))
            for start, word in enumerate(words) if word in terms
        ), default=0)
        # A single generic match gives no boost. Keep hybrid rank as the baseline.
        coverage = max(0, nearby - 1) / max(1, len(terms) - 1)
        return rank - MAX_RANK_BOOST * coverage

    return [passage for _, passage in sorted(enumerate(ranked), key=score)]


@router.get("/api/documents")
def list_documents(user: dict = Depends(current_user)):
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(
            "SELECT id, filename FROM documents WHERE status = 'extracted' AND owner_id = ? ORDER BY id DESC",
            (user["id"],),
        )]


@router.get("/api/documents/{document_id}/search")
def search_endpoint(
    question: str = Query(min_length=1, max_length=500),
    mode: Literal["bm25", "hybrid"] = "hybrid",
    rerank: bool = True,
    document_id: int = Depends(owned_document),
):
    return search(document_id, question, mode, rerank)


def search(
    document_id: int,
    question: str = Query(min_length=1, max_length=500),
    mode: Literal["bm25", "hybrid"] = "hybrid",
    rerank: bool = True,
):
    return search_passages(document_id, correct_document_typos(document_id, question), mode, rerank)



BROAD_QUERY = re.compile(r"\b(?:all|list|compare|contrast|differences?|similarities|components|across|every|comprehensive|versus|vs)\b", re.I)
DETAIL_QUERY = re.compile(r"\b(?:why|explain|describe|details?|detailed|steps|how does|how do)\b", re.I)


def retrieval_limits(question):
    """Base rank allowance, maximum passages and distance from best cosine."""
    if BROAD_QUERY.search(question):
        return 8, 20, 0.18
    if DETAIL_QUERY.search(question):
        return 5, 10, 0.12
    return 3, 5, 0.08


def select_passages(question, ranked, semantic, *, byte_budget=15000):
    """Preserve hybrid leaders, then expand for close semantic neighbors."""
    base, maximum, margin = retrieval_limits(question)
    scores = {(p["section_id"], p["passage_index"]): p["cosine"] for p in semantic}
    cutoff = max(0.35, max(scores.values(), default=0) - margin)
    selected, seen = [], set()
    for p in ranked:
        key = (p["section_id"], p["passage_index"])
        if len(selected) >= base and scores.get(key, 0) < cutoff:
            continue
        identity = (p.get("document_id"), " ".join(p["text"].split()))
        if not identity[1] or identity in seen:
            continue
        size = len(p["text"].encode("utf-8"))
        if size > byte_budget and selected:
            continue
        selected.append({k: v for k, v in p.items() if k != "cosine"})
        seen.add(identity)
        byte_budget -= size
        if len(selected) == maximum:
            break
    return selected

def search_passages(document_id, question, mode="hybrid", rerank=True, *, pool=False):
    limit = 5
    window = max(12, 2 * retrieval_limits(question)[1])
    keyword_limit = limit if mode == "bm25" else window
    # A single project is a scope constraint. Multi-project comparisons retain both.
    projects = set(PROJECT_REFERENCE.findall(question))
    words = re.findall(r"[^\W_]+", question.casefold())
    terms = dict.fromkeys(word for word in words if word not in STOP_WORDS)
    soft = [word for word in terms if word in SOFT_TERMS]
    terms = {word: None for word in terms if word not in SOFT_TERMS}
    if not terms:
        terms = dict.fromkeys(soft)
        soft = []
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM documents WHERE id=?", (document_id,)).fetchone():
            raise HTTPException(404, "Document not found.")
        if not words:
            return []
        phrases = list(terms)
        anchors = re.findall(r"\b(?:project|section|chapter|case)\s+\d+\b", question.casefold())
        for word in terms:
            # Match labels typed without their space, such as "project1".
            spaced = re.sub(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", " ", word)
            if spaced != word:
                phrases.append(spaced)
                anchors.append(spaced)
        # Technical documents can describe search as retrieval.
        if mode == "hybrid" and terms.keys() & {"search", "searching", "retrieval", "retrieve"}:
            phrases = list(dict.fromkeys([*phrases, "search", "retrieval"]))
        query = " OR ".join(f'"{phrase}"' for phrase in phrases)
        soft_query = " OR ".join(f'"{word}"' for word in soft)
        rows = db.execute("""
            WITH supporting AS MATERIALIZED (
                SELECT passage_search.rowid AS search_id, bm25(passage_search) AS score
                FROM passage_search
                JOIN chunks c ON c.id = passage_search.section_id
                WHERE passage_search MATCH ? AND c.document_id = ?
            )
            SELECT c.source_label, c.page_number, p.section_id, p.passage_index, p.text
            FROM passage_search
            JOIN passages p ON p.section_id = passage_search.section_id
                           AND p.passage_index = passage_search.passage_index
            JOIN chunks c ON c.id = p.section_id
            LEFT JOIN supporting ON supporting.search_id = passage_search.rowid
            WHERE passage_search MATCH ? AND c.document_id = ?
            ORDER BY bm25(passage_search) + COALESCE(
                max(supporting.score, ? * bm25(passage_search)), 0
            ), c.chunk_index, p.passage_index LIMIT ?
        """, (soft_query or '""', document_id, query, document_id,
              SOFT_BONUS_LIMIT, keyword_limit)) if terms else ()
        keyword = [dict(row) for row in rows]
        if mode == "bm25" and len(projects) != 1:
            return keyword
        passages = [dict(row) for row in db.execute("""
            SELECT c.source_label, c.page_number, p.section_id, p.passage_index, p.text
            FROM passages p JOIN chunks c ON c.id = p.section_id
            WHERE c.document_id = ?
            ORDER BY c.chunk_index, p.passage_index
        """, (document_id,))]

        if len(projects) == 1:
            sections = list(db.execute(
                "SELECT id, text FROM chunks WHERE document_id = ? ORDER BY chunk_index",
                (document_id,),
            ))

    if len(projects) == 1:
        passages = scope_project(passages, sections, next(iter(projects)))
        scoped = {(p["section_id"], p["passage_index"]): p for p in passages}
        keyword = [
            scoped[key] for p in keyword
            if (key := (p["section_id"], p["passage_index"])) in scoped
        ]
    if mode == "bm25":
        return keyword[:limit]
    semantic = semantic_matches(question, passages, limit=window)
    ranked = fuse_rankings(keyword, semantic, len(keyword) + len(semantic))
    if rerank:
        ranked = rerank_candidates(ranked, question)
    if anchors:
        # Rank the requested identifier ahead of similarly worded passages about other items.
        pattern = re.compile("|".join(
            r"(?<!\w)" + r"\s*".join(map(re.escape, anchor.split())) + r"(?!\w)"
            for anchor in anchors
        ), re.IGNORECASE)
        ranked.sort(key=lambda passage: not pattern.search(passage["text"]))
    if pool:
        return ranked[:window]
    return select_passages(question, ranked, semantic)
