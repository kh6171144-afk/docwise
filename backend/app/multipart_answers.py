"""Retrieve and cite the separate pieces of a question."""
import re

from app.retrieval import search_passages
from app.structured_answers import cited, compact, scoped_rows

POPULATION = re.compile(
    r"\b(?P<direction>greater|larger|smaller) in population\b[^?:]*[?:]\s*"
    r"(?P<first>[^?]+?),?\s+or\s+(?P<second>[^?]+)",
    re.I,
)
COMPOUND = re.compile(r"[,;]?\s+and\s+(?=(?:what|which|who|when|where|why|how)\b)", re.I)
PSEUDOCODE = re.compile(
    r"\bpseudo\s*code\b[^?]{0,100}?\bstep\s+(\d+)\s+of\s+(?:the\s+)?([^?.]+)",
    re.I,
)
INTEGER = r"(?<![\w.,])(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?![\w.]|,[0-9])"
MODEL_PART = re.compile(r"^what model (?:is|was) (?:the )?(.+?) based on$", re.I)
CHALLENGE_PART = re.compile(r"^what (?:presents|poses) a challenge (?:to|for) it$", re.I)
CHALLENGE_EVIDENCE = re.compile(
    r"(?:^|[.!?]\s+|\n)([A-Za-z][^.!?\n]{6,135})\s+(?:presents|poses) a challenge"
    r"\s+(?:to|for)\s+([^,.!?]{3,100})", re.I
)
GROUP_FILLER = {
    "a", "an", "the", "by", "from", "who", "were", "are", "of", "in", "with",
    "interviewed", "respondents", "people", "sample", "survey",
}


def phrase_pattern(phrase):
    return r"\s+".join(map(re.escape, phrase.split()))


def partial_answer(claims, missing):
    result = {"claims": claims}
    if missing:
        result.update(status="partial" if claims else "not_mentioned",
                      message="I couldn't verify " + "; ".join(missing) + " in the document.")
    return result


def group_count(document_id, rows, label, other_label):
    words = re.findall(r"[^\W\d_]+", label.casefold())
    other_words = set(re.findall(r"[^\W\d_]+", other_label.casefold()))
    distinct = [word for word in words if word not in other_words and word not in GROUP_FILLER]
    if not distinct:
        return None

    group = r"(?<!\w)" + r"[\s-]+".join(map(re.escape, distinct)) + r"(?!\w)"
    patterns = [
        re.compile(r"(?P<count>" + INTEGER + r")\s+(?:respondents?\s+)?"
                   r"(?:were|are|was|is)\s+" + group, re.I),
        re.compile(group + r"\s+(?:sampling\s+frame|interviews?)\s*"
                   r"\(\s*(?P<count>" + INTEGER + r")\s+(?:completed\s+)?interviews?\)", re.I),
    ]
    sections = {p["section_id"] for p in search_passages(document_id, label + " survey sample count")}
    matches = {}
    for row in rows:
        if row["id"] not in sections:
            continue
        for pattern in patterns:
            for match in pattern.finditer(row["text"]):
                number = int(match["count"].replace(",", ""))
                matches.setdefault(number, (row, match.group()))
    if len(matches) != 1:
        return None
    number, (row, quote) = next(iter(matches.items()))
    return number, row, quote


def compare_populations(document_id, match):
    labels = match["first"].strip(), match["second"].strip()
    rows = scoped_rows(document_id)
    if not rows:
        return None
    counts = [
        group_count(document_id, rows, labels[0], labels[1]),
        group_count(document_id, rows, labels[1], labels[0]),
    ]
    winner = None
    if all(counts) and counts[0][0] != counts[1][0]:
        select = min if match["direction"].casefold() == "smaller" else max
        winner = select(range(len(counts)), key=lambda i: counts[i][0])
    claims = []
    missing = []
    for i, (label, count) in enumerate(zip(labels, counts)):
        if count is None:
            missing.append("the count for " + label)
            continue
        number, row, quote = count
        sentence = f"{label}: {number:,}."
        if i == winner:
            sentence += f" This is the {match['direction'].casefold()} group."
        claims.append(cited(row, sentence, quote))
    return partial_answer(claims, missing)


def claim_from_passage(passage, sentence, quote):
    return {
        "sentence": compact(sentence), "quote": quote,
        "source_label": passage["source_label"], "section_id": passage["section_id"],
        "passage_index": passage["passage_index"],
        **{key: passage[key] for key in ("document_id", "filename") if key in passage},
    }


def direct_relationship(part, passages, previous):
    basis = MODEL_PART.fullmatch(part)
    if basis:
        subject = re.split(r"\s+of\s+(?:this|the)\s+(?:paper|report|document)\b", basis[1], flags=re.I)[0]
        subjects = [(subject, passages)]
        named = re.fullmatch(r"([A-Z][A-Z0-9-]{2,})\s+(.+)", subject)
        if named:
            # A question can name the paper while the paper describes its own method as "our algorithm".
            mentions = re.compile(r"\b" + re.escape(named[1]) + r"\b", re.I)
            matching_documents = {
                p.get("document_id") for p in passages if mentions.search(p["text"])
            }
            subjects.append((named[2], [p for p in passages if p.get("document_id") in matching_documents]))
        for label, candidates in subjects:
            pattern = re.compile(
                r"(?<!\w)" + phrase_pattern(label)
                + r"\s+(?:is|was)\s+based\s+on\s+([^,.!?]{3,100})", re.I
            )
            matches = [(p, match) for p in candidates if (match := pattern.search(p["text"]))]
            if matches and len({compact(match[1]).casefold() for _, match in matches}) == 1:
                passage, match = matches[0]
                return claim_from_passage(passage, match[1], match.group())
    if previous and CHALLENGE_PART.fullmatch(part):
        model = compact(previous["sentence"]).casefold()
        acronym = re.findall(r"\(([A-Z]{2,}[a-z]?)\)", previous["sentence"])
        names = [model.split("(")[0].strip(), *(value.casefold() for value in acronym)]
        for passage in passages:
            for match in CHALLENGE_EVIDENCE.finditer(passage["text"]):
                target = compact(match[2]).casefold()
                if any(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", target) for name in names):
                    return claim_from_passage(passage, match[1].strip(), match.group().strip())
    return None


def extract_part(document_id, part, context, previous, generate, retrieve=None, *, collect=False, supports=None):
    dependent = re.search(r"\b(?:it|its|they|their|that one|the same)\b", part, re.I)
    topic = (previous["sentence"] if previous else context) if dependent else ""
    if dependent and previous and collect:
        topic = f"{context} {previous['sentence']}"
    if not collect:
        topic = previous["sentence"] if previous else context
    retrieve = retrieve or search_passages
    passages = retrieve(document_id, f"{part} {topic}")
    direct = direct_relationship(part, passages, previous)
    if direct:
        return [direct] if collect else direct
    if not collect:
        passages = passages[:4]
    if not passages:
        return [] if collect else None
    evidence = [
        {"id": i, "text": p["text"], **({"document": p["filename"]} if "filename" in p else {})}
        for i, p in enumerate(passages, 1)
    ]
    draft = generate(
        f"{part}?\nContext for pronouns and topic: {topic}\n"
        "Answer only this part. Copy the shortest exact phrase that answers it into sentence. "
        "In quote, copy a complete supporting sentence or enough nearby words to show the relationship. "
        "Both must be copied directly from the same passage. Leave claims empty if the part is unanswered. "
        + ("For each distinct answer required by this part, keep a separate supported claim. "
           "Keep verified facts from other passages even if a different requested fact is missing." if collect else ""),
        evidence,
    )
    if not draft.claims and re.match(r"^(where|why|when)\b", part, re.I):
        draft = generate(
            f"{part}? Context: {topic}\n"
            "Look for the specific event or subject. For a location check destination phrases. "
            "For a reason check causal clauses. Copy the exact answering words as sentence "
            "and the complete original sentence as quote. Leave claims empty if unsupported.",
            evidence,
        )
    verified = []
    seen = set()
    for claim in draft.claims:
        if not 1 <= claim.source <= len(passages):
            continue
        passage = passages[claim.source - 1]
        if not claim.quote.strip():
            continue
        source_quote = re.search(phrase_pattern(claim.quote), passage["text"], re.I)
        answer_span = compact(claim.sentence).strip(" .:;")
        if not source_quote or not answer_span:
            continue
        quote = source_quote.group()
        exact_answer = re.search(r"(?<!\w)" + phrase_pattern(answer_span) + r"(?!\w)", quote, re.I)
        if not exact_answer or (supports and not supports(part, exact_answer.group(), quote)):
            continue
        key = compact(exact_answer.group()).casefold().rstrip(".")
        if key in seen:
            continue
        result = claim_from_passage(passage, exact_answer.group(), quote)
        if not collect:
            return result
        seen.add(key)
        verified.append(result)
    return verified if collect else None


def loop_for_step(code, step):
    step_words = {w.rstrip("s") for w in re.findall(r"[a-z]+", step.casefold()) if len(w) > 3}
    loops = []
    stack = []
    offset = 0
    for line in code.splitlines(keepends=True):
        header = re.match(r"\s*for\s+([A-Za-z]+)\s+in\b", line, re.I)
        if header:
            stack.append((offset, header[1].casefold() in step_words))
        elif re.match(r"\s*end\s+for\b", line, re.I) and stack:
            start, relevant = stack.pop()
            if relevant:
                loops.append(code[start:offset + len(line)].strip())
        offset += len(line)
    return loops[0] if len(loops) == 1 and not stack else None


def appendix_pseudocode(document_id, match):
    number, method = match.groups()
    method = re.sub(r"\s+(?:method|algorithm)$", "", method.strip(), flags=re.I)
    if not method:
        return None
    rows = scoped_rows(document_id)
    if not rows:
        return None
    method_pattern = r"(?<!\w)" + phrase_pattern(method) + r"(?!\w)"
    step_ids = {
        p["section_id"] for p in search_passages(document_id, f"{method} step {number} numbered steps")
    }
    code_ids = {
        p["section_id"] for p in search_passages(document_id, f"Algorithm {method} pseudocode appendix function")
    }
    step_pattern = re.compile(rf"(?m)^[ \t]*{number}\.[ \t]+[^\n]+(?:\n(?![ \t]*\d+\.[ \t])[^\n]+){{0,2}}?(?=\n[ \t]*\d+\.[ \t]|\n\s*\n|\Z)")
    code_pattern = re.compile(
        r"^[ \t]*Algorithm[ \t]+\d+[ \t:.]+" + method_pattern
        + r"[^\n]*\n([ \t]*function\b[\s\S]*?^[ \t]*end[ \t]+function\b)", re.I | re.M
    )
    steps = [(row, found.group().strip()) for row in rows
             if row["id"] in step_ids and re.search(method_pattern, row["text"], re.I)
             for found in step_pattern.finditer(row["text"])]
    if len(steps) != 1:
        return partial_answer([], [f"step {number} of {method}"])
    row, step = steps[0]
    claims = [cited(row, compact(step), step)]
    loops = []
    for row in rows:
        if row["id"] not in code_ids:
            continue
        for found in code_pattern.finditer(row["text"]):
            loop = loop_for_step(found[1], step)
            if loop:
                loops.append({**cited(row, "The appendix implements this in the following loop.", loop),
                              "format": "code"})
    if len(loops) != 1:
        return partial_answer(claims, ["the matching appendix pseudocode"])
    return partial_answer(claims + loops, [])


def multipart_answer(document_id, question, generate, *, resolve=None, supports=None):
    population = POPULATION.search(question)
    if population:
        return compare_populations(document_id, population)
    pseudocode = PSEUDOCODE.search(question)
    if pseudocode:
        return appendix_pseudocode(document_id, pseudocode)
    return compound_answer(document_id, question, generate, resolve=resolve, supports=supports)


def compound_parts(question):
    parts = [part.strip(" ?") for part in COMPOUND.split(question)]
    if 2 <= len(parts) <= 3 and re.match(r"^(?:what|which|who|when|where|why|how)\b", parts[0], re.I):
        return parts
    return []


def compound_answer(document_id, question, generate, retrieve=None, *, resolve=None, supports=None):
    parts = compound_parts(question)
    if not parts:
        return None
    claims = []
    missing = []
    for i, part in enumerate(parts):
        verified = resolve(part) if resolve else None
        if verified is None:
            verified = extract_part(
                document_id, part, parts[0] if i else "", claims[0] if i and claims else None,
                generate, retrieve, collect=True, supports=supports,
            )
        if verified:
            for claim in verified:
                if claim not in claims:
                    claims.append(claim)
        else:
            missing.append(f"the answer to '{part}?'")
    return partial_answer(claims, missing)
