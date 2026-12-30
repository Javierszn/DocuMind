import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence

from documind.domain.chunking import SENTENCE
from documind.domain.entities import DocumentChunk, Evidence

STOPWORDS = frozenset(
    """
    a al algo ante asi aun como con cual cuales cuando cuanta cuantas cuanto cuantos de del
    desde donde durante e el ella ellos en entre era es esa ese eso esta este estos ha hay la
    las le les lo los me mi necesito nos o para pero por porque puede pueden puedo que quien
    quienes se segun ser si sobre son su sus te tiene un una unos y ya
""".split()
)
ALIASES = {"limite": "tope", "maximo": "tope", "mfa": "multifactor"}
NUMBER = re.compile(r"\d|\b(?:uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)\b")


def normalize(text: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    )


def terms(text: str) -> list[str]:
    words = re.findall(r"[^\W_]+", normalize(text))
    tokens = []
    for word in words:
        if word in STOPWORDS or len(word) == 1 and not word.isdigit():
            continue
        if word.endswith("ces") and len(word) > 4:
            word = word[:-3] + "z"
        elif len(word) > 5 and word.endswith(("iones", "ales", "ores", "des")):
            word = word[:-2]
        elif len(word) > 3 and word.endswith(("as", "es", "os", "is", "us")):
            word = word[:-1]
        tokens.append(ALIASES.get(word, word))
    return tokens


def tokenize_chunk(chunk: DocumentChunk) -> Counter[str]:
    context = " ".join((chunk.section_title or "", chunk.document_title, chunk.text))
    return Counter(terms(context))


def best_excerpt(question: str, chunk: DocumentChunk, required: set[str]) -> str | None:
    boundaries = [0, *(match.end() for match in SENTENCE.finditer(chunk.text)), len(chunk.text)]
    heading = set(terms(chunk.section_title or ""))
    numeric = bool(re.search(r"\bcuant[oa]s?\b", normalize(question)))
    matches = []
    numeric_sentences: list[tuple[int, int]] = []
    for index in range(len(boundaries) - 1):
        for length in (1, 2):
            if index + length >= len(boundaries):
                continue
            excerpt = chunk.text[boundaries[index] : boundaries[index + length]].strip()
            present = set(terms(excerpt))
            if not present.intersection(required) or not required <= present | heading:
                continue
            if numeric and not NUMBER.search(normalize(excerpt)):
                continue
            if numeric and length == 1 and required <= present:
                numeric_sentences.append((boundaries[index], boundaries[index + 1]))
            matches.append((len(present & required), -len(excerpt), excerpt))
    # A broad quantity question can have several values under different conditions.
    # Preserve the qualifiers when those answers occur together in one short span.
    if len(numeric_sentences) > 1:
        start, end = numeric_sentences[0][0], numeric_sentences[-1][1]
        if end - start <= 420:
            return chunk.text[start:end].strip()
    return max(matches)[2] if matches else None


def rank(
    question: str,
    chunks: Sequence[DocumentChunk],
    minimum: float,
    dense: dict[str, float] | None = None,
) -> list[Evidence]:
    query = Counter(terms(question))
    if not query or not chunks:
        return []
    documents = [tokenize_chunk(chunk) for chunk in chunks]
    frequencies: Counter[str] = Counter()
    for document in documents:
        frequencies.update(document.keys())
    count = len(documents)
    idf = {term: math.log1p((count - df + 0.5) / (df + 0.5)) for term, df in frequencies.items()}
    unknown_weight = math.log1p((count + 0.5) / 0.5)
    weights = {term: idf.get(term, unknown_weight) for term in query}
    total_weight = sum(weights.values())
    query_norm = math.sqrt(
        sum((frequency * weights[term]) ** 2 for term, frequency in query.items())
    )
    avg_length = max(1.0, sum(doc.total() for doc in documents) / count)
    results = []
    for chunk, doc in zip(chunks, documents, strict=True):
        common = query.keys() & doc.keys()
        coverage = sum(weights[term] for term in common) / total_weight
        bm25_norm = 1.2 * (0.25 + 0.75 * doc.total() / avg_length)
        bm25 = sum(weights[term] * doc[term] / (doc[term] + bm25_norm) for term in common)
        doc_norm = math.sqrt(sum((frequency * idf[term]) ** 2 for term, frequency in doc.items()))
        cosine = (
            sum(query[term] * doc[term] * weights[term] ** 2 for term in common)
            / (query_norm * doc_norm)
            if doc_norm
            else 0.0
        )
        lexical = 0.5 * coverage + 0.3 * bm25 / total_weight + 0.2 * cosine
        excerpt = best_excerpt(question, chunk, set(query)) if common else None
        if dense is None:
            if excerpt and lexical >= minimum:
                results.append(Evidence(chunk, excerpt, lexical))
        else:
            semantic = max(0.0, min(1.0, dense.get(chunk.id, 0.0)))
            score = max(lexical, 0.45 * lexical + 0.55 * semantic)
            if score >= minimum and (excerpt or semantic >= 0.55):
                results.append(Evidence(chunk, excerpt or chunk.text, score))
    results.sort(key=lambda result: result.score, reverse=True)
    unique: dict[tuple[str, str, str], Evidence] = {}
    for result in results:
        key = (result.chunk.document_id, result.chunk.location, result.excerpt)
        unique.setdefault(key, result)
    return list(unique.values())[:6]
