import re

WORDS_PER_CHUNK = 200
OVERLAP_WORDS = 40


def split_section(text):
    """Yield overlapping passages while retaining the original inner whitespace."""
    words = list(re.finditer(r"\S+", text))
    step = WORDS_PER_CHUNK - OVERLAP_WORDS
    for start in range(0, len(words), step):
        end = min(start + WORDS_PER_CHUNK, len(words))
        yield text[words[start].start():words[end - 1].end()]
        if end == len(words):
            break
