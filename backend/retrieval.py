"""Extractive ranking over chunks the caller has already authorized."""

import re
from collections import defaultdict
from dataclasses import dataclass

NO_ANSWER = "Not found in the indexed documents."
RETRIEVAL_VERSION = "extractive-v1"

STOPWORDS = set("""
a about after am an and any are as at be been being can could did do does for from had has have how
i if in into is it its listed me of on or our show state stated tell than that the their them these
they this those to us was were what when where which who why will with would you your find please
according answer cite document documents evidence indexed question separately snippet source s
""".split())

ROLE_WORDS = set("""
bill buyer customer distributor gst gstin id identifier invoice legal manufacturer manufacture manufactured
name number original party purchase record registrant registration seller sold supplied supplier tax vendor
belong belongs provide provided document separately sample reference
""".split())

TERM_GROUPS = (
    {"claim", "remedy", "request"},
    {"deadline", "interval", "limit", "within", "window", "due"},
    {"delay", "delayed", "late"},
    {"cold-chain", "refrigerated", "temperature-controlled"},
    {"delivery", "receipt", "receiving"},
    {"filing", "file", "submitted", "received"},
    {"footwear", "boot", "shoe"},
    {"lumber", "timber", "wood"},
    {"manufacturer", "manufactured", "manufacture", "producer"},
    {"seller", "supplier", "supplied", "vendor", "distributor"},
    {"gstin", "registration", "registrant"},
)
TERM_ALIASES = {term: group for group in TERM_GROUPS for term in group}
WORD = re.compile(r"[^\W_]+(?:[-./][^\W_]+)*", re.UNICODE)
DURATION = re.compile(
    r"\b(?:within|no\s+later\s+than|at\s+most|must\s+(?:be\s+)?(?:filed|sent|received|submitted)\s+(?:in|by))\s+"
    r"(?P<interval>\d+\s+(?:(?:calendar|business|working)\s+)?(?:minute|hour|day|week|month|year)s?)"
    r"(?P<anchor>\s+(?:after|from|of|before|following)\s+[^.;\n]{4,100})?",
    re.I,
)
OVERRIDE = re.compile(r"\b(?:overrid\w+|supersed\w+|takes precedence|in place of|instead of|replaces?)\b", re.I)
NEGATED_RULE = re.compile(
    r"\b(?:does not|do not|shall not|is not intended to|doesn't)\s+[^.!?]{0,55}"
    r"\b(?:amend|change|establish|modify|replace|set|state|override|supply)\b[^.!?]{0,55}"
    r"\b(?:deadline|interval|limit|schedule|agreement|period|window)\b", re.I,
)
SELLER = re.compile(r"\b(?:supplier|supplied|vendor|seller|sold|distributor)\b", re.I)
MAKER = re.compile(r"\b(?:manufacturer|manufactured|producer|produced)\b", re.I)
BUYER = re.compile(r"\b(?:buyer|bill[- ]to|customer|purchaser)\b", re.I)
REGISTRANT = re.compile(r"\b(?:registrant|registered (?:company|party|entity|business|name))\b", re.I)
TAX_ID = re.compile(r"\b(?:gstin|gst (?:identifier|number|registration)|(?:tax|vat) id(?:entifier)?)\b", re.I)
IDENTIFIER = re.compile(r"(?=[\w./-]*\d)(?=[\w./-]*[a-z])[\w]+(?:[./-][\w]+)*", re.I)


def _word_set(text: str) -> set[str]:
    normalized = text.casefold().replace("temperature controlled", "temperature-controlled")
    normalized = normalized.replace("cold chain", "cold-chain")
    words = set()
    for word in WORD.findall(normalized):
        if word in STOPWORDS:
            continue
        if len(word) > 4 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
            word = word[:-1]
        words.add(word)
    return words


def search_terms(query: str) -> list[str]:
    """Return bounded normalized terms for a parameterized, quoted FTS OR query."""
    explicit = sorted(_word_set(query), key=lambda term: (term in ROLE_WORDS, -len(term), term))
    alternatives = sorted({alias for term in explicit for alias in TERM_ALIASES.get(term, ())})
    return list(dict.fromkeys(explicit + alternatives))[:40]


def _matched(terms: set[str], source: set[str], *, aliases: bool = True) -> set[str]:
    return {
        term for term in terms
        if term in source or (aliases and TERM_ALIASES.get(term, set()) & source)
    }


@dataclass
class Passage:
    citation: dict
    words: set[str]
    subject: set[str]
    value: str

    @classmethod
    def from_candidate(cls, candidate: dict):
        title = str(candidate.get("title") or "Untitled document")
        text = str(candidate.get("text") or "")
        context = str(candidate.get("context") or "")
        kind = str(candidate.get("kind") or "paragraph")
        citation = {
            "document_id": candidate["document_id"], "title": title, "page": candidate["page"],
            "text": text, "context": context, "bbox": candidate.get("bbox"), "kind": kind,
        }
        title_without_extension = re.sub(r"\.[A-Za-z]+$", "", title)
        subject = _word_set(f"{title_without_extension} {context}")
        source_value = candidate.get("value")
        if source_value is None and kind.startswith("field:"):
            source_value = text.partition(":")[2] or text
        value = str(source_value).strip() if source_value is not None and not isinstance(source_value, (dict, list)) else ""
        return cls(citation, _word_set(text), subject, value)

    @property
    def document_id(self):
        return self.citation["document_id"]

    @property
    def page(self):
        return self.citation["page"]

    @property
    def text(self):
        return self.citation["text"]

    @property
    def kind(self):
        return self.citation["kind"]


def _result(statements: list[str], evidence: list[Passage]) -> dict:
    citations = []
    seen = set()
    for item in evidence:
        key = (item.document_id, item.page, item.text)
        if key not in seen:
            citations.append(item.citation)
            seen.add(key)
    return {"answer": "\n\n".join(dict.fromkeys(statements)) if citations else NO_ANSWER, "citations": citations}


def _excerpt(text: str, max_length: int = 520) -> str:
    clean = " ".join(text.split())
    if len(clean) <= max_length:
        return clean
    return clean[:max_length].rsplit(" ", 1)[0] + "…"


def _locations(items: list[Passage]) -> dict:
    subjects = defaultdict(set)
    for item in items:
        subjects[item.document_id].update(item.words | item.subject)
    return subjects


def _distinct_values(items: list[Passage]) -> list[Passage]:
    values = {}
    for item in items:
        key = (item.document_id, item.value.casefold())
        if item.value and (key not in values or item.page < values[key].page):
            values[key] = item
    return list(values.values())


def _select(fields: dict, roles: tuple[str, ...], topic: set[str], subjects: dict,
            doc: str | None = None) -> list[Passage]:
    options = _distinct_values([
        item for role in roles for item in fields.get(role, [])
        if doc is None or item.document_id == doc
    ])
    ranked = []
    for item in options:
        local = item.subject | item.words | _word_set(item.value)
        all_terms = subjects[item.document_id]
        coverage = _matched(topic, local | all_terms)
        if topic and len(coverage) < max(1, (len(topic) + 1) // 2):
            continue
        score = (len(coverage), len(_matched(topic, local)), len(_matched(topic, local, aliases=False)))
        ranked.append((score, item))
    if not ranked:
        return []
    best = max(score for score, _ in ranked)
    return [value for score, value in ranked if score == best][:4]


def _same_name(left: str, right: str) -> bool:
    def normalize(name):
        return re.sub(r"[^\w]+", "", name.casefold().replace("&", "and"))

    return bool(left and right and normalize(left) == normalize(right))


def _entity_answer(query: str, items: list[Passage], fields: dict) -> dict | None:
    has_seller, has_maker = bool(SELLER.search(query)), bool(MAKER.search(query))
    has_buyer, has_registrant = bool(BUYER.search(query)), bool(REGISTRANT.search(query))
    has_tax = bool(TAX_ID.search(query))
    if not (has_seller or has_maker or has_buyer or has_registrant or has_tax):
        return None
    # A party name can be a search qualifier, for example "invoice total from the supplier".
    if not has_tax and not re.search(r"\b(?:who|which|name|identify|tell|seller|supplier|vendor|manufacturer|buyer|registrant)\b", query, re.I):
        return None
    clauses = [clause.strip() for clause in re.split(r"[?,;]|\band\b", query, flags=re.I) if clause.strip()]
    subjects = _locations(items)
    notes, evidence = [], []
    documents = set()
    retained_topic = set()
    for clause in clauses:
        has_clause_tax = bool(TAX_ID.search(clause))
        seller, maker = bool(SELLER.search(clause)), bool(MAKER.search(clause))
        buyer, registrant = bool(BUYER.search(clause)), bool(REGISTRANT.search(clause))
        topic = _word_set(clause) - ROLE_WORDS
        if topic and not has_clause_tax and (seller or not (maker or buyer or registrant) and has_seller and len(topic) <= 4):
            retained_topic = topic
            for selected in _select(fields, ("vendor",), topic, subjects):
                documents.add(selected.document_id)
                notes.append(f"The supplier on “{selected.citation['title']}” is {selected.value}.")
                evidence.append(selected)
        primary_doc = next(iter(documents)) if len(documents) == 1 else None
        if maker and not has_clause_tax:
            for selected in _select(fields, ("manufacturer",), topic or retained_topic, subjects, primary_doc):
                notes.append(f"The manufacturer on “{selected.citation['title']}” is {selected.value}.")
                evidence.append(selected)
        if (buyer or registrant) and not has_clause_tax:
            role = "buyer" if buyer else "registrant"
            for selected in _select(fields, (role,), topic, subjects, primary_doc if buyer else None):
                notes.append(f"The {role} on “{selected.citation['title']}” is {selected.value}.")
                evidence.append(selected)
        if seller and not topic and not has_clause_tax:
            for selected in _select(fields, ("vendor",), retained_topic, subjects):
                documents.add(selected.document_id)
                notes.append(f"The supplier on “{selected.citation['title']}” is {selected.value}.")
                evidence.append(selected)
        if not has_clause_tax:
            continue

        if maker:
            manufacturers = _select(fields, ("manufacturer",), topic or retained_topic, subjects, primary_doc)
            matched = []
            for producer in manufacturers:
                direct = _select(fields, ("manufacturer_gstin",), set(), subjects, producer.document_id)
                matches = [r for r in fields.get("registrant", []) if _same_name(r.value, producer.value)]
                linked = [(direct_id, []) for direct_id in direct]
                for registration in matches:
                    ids = _select(fields, ("registrant_gstin",), set(), subjects, registration.document_id)
                    linked.extend((item, [registration]) for item in ids if item.page == registration.page)
                for item, identity in linked:
                    matched.append(item)
                    notes.append(f"The GSTIN listed for manufacturer {producer.value} is {item.value}.")
                    evidence.extend([producer, *identity, item])
            if not matched:
                notes.append(f"Manufacturer GSTIN. {NO_ANSWER}")
            continue

        parties = (("buyer", "buyer_gstin"),) if buyer else (
            (("registrant", "registrant_gstin"),) if registrant else
            (("vendor", "vendor_gstin"),) if seller else
            (("vendor", "vendor_gstin"), ("registrant", "registrant_gstin"))
        )
        selected_pair = []
        for party_key, id_key in parties:
            for identity in _select(fields, (party_key,), topic or retained_topic, subjects):
                ids = _select(fields, (id_key,), set(), subjects, identity.document_id)
                selected_pair.extend((identity, item) for item in ids if item.page == identity.page)
        for identity, item in selected_pair:
            notes.append(f"The GSTIN listed for {identity.value} is {item.value}.")
            evidence.extend([identity, item])
        if not selected_pair:
            notes.append(f"GSTIN. {NO_ANSWER}")
    return _result(notes, evidence)


def _interval_answer(query: str, terms: set[str], items: list[Passage]) -> dict | None:
    if not re.search(r"\b(?:deadline|due|time (?:limit|frame)|how (?:many days|long)|filing interval|filing period|window)\b", query, re.I):
        return None
    # Match the subject separately from words that describe every deadline.
    subject = terms - set("""
    deadline due time limit timeframe day calendar long many filing interval period window agreement contract
    standard general different compare notice service rule claim remedy request state supply applicable
    """.split())
    ranked = []
    notices = []
    for item in items:
        match = DURATION.search(item.text)
        if NEGATED_RULE.search(item.text) and ("notice" in item.words | item.subject):
            notices.append(item)
        if match and not NEGATED_RULE.search(item.text):
            direct = _matched(subject, item.words)
            context = _matched(subject, item.subject)
            relevance = len(direct) * 3 + len(context - direct)
            ranked.append((relevance, item, match, direct | context))
    ranked.sort(key=lambda row: (-row[0], -bool(OVERRIDE.search(row[1].text)), row[1].page))
    if not ranked:
        return _result([], [])
    score, first, interval, covered = ranked[0]
    unsupported_risk = (subject & {"warranty", "refund", "penalty", "cancellation", "renewal"}) - covered
    if unsupported_risk or (subject and len(covered) < max(1, (len(subject) + 1) // 2)):
        return _result([], [])

    clause = re.match(r"\s*(\d+(?:\.\d+)+)\b", first.text)
    reference = f"clause {clause[1]}" if clause else "the best-matching passage"
    statements = [f"The filing window in {reference} is {interval.group(0).strip()}."]
    evidence = [first]
    overriding = OVERRIDE.search(first.text)
    explicit_reference = re.search(r"\b(?:section|clause)\s+0*(\d+)(?:\.(\d+))?\b", first.text, re.I)
    related = []
    for other_score, item, other, _ in ranked[1:]:
        if other.group("interval").casefold() == interval.group("interval").casefold():
            continue
        same_scope = other_score >= max(2, score - 2)
        referent = False
        if explicit_reference:
            section = rf"^\s*0*{explicit_reference[1]}\."
            pattern = section if not explicit_reference[2] else rf"{section}{explicit_reference[2]}\b"
            referent = bool(re.match(pattern, item.citation["context"]) or re.match(pattern, item.text))
        if same_scope or (overriding and item.document_id == first.document_id and referent):
            related.append((item, other, referent))
    for item, other, referent in related[:2]:
        evidence.append(item)
        other_window = f"{other['interval']}{other['anchor'] or ''}".strip()
        if overriding and referent:
            statements.append(f"The selected clause expressly overrides the referenced rule, which gives a window of {other_window}.")
        else:
            statements.append(f"Another source passage specifies a window of {other_window}. Check both scopes before applying either window.")
    for item in notices:
        if re.search(r"\bnotice\b", query, re.I) and covered <= _matched(subject, item.words | item.subject):
            statements.append(f"The notice describes its own role. “{_excerpt(item.text, 320)}”")
            evidence.append(item)
            break
    return _result(statements, evidence)


GENERAL_FIELDS = (
    (re.compile(r"\b(?:original|underlying) (?:invoice|bill)\b", re.I), "original_invoice"),
    (re.compile(r"\b(?:invoice|bill)\s+(?:number|no\.?|reference)\b", re.I), "invoice_number"),
    (re.compile(r"\b(?:invoice|bill)\s+date\b", re.I), "invoice_date"),
    (re.compile(r"\bcurrency\b", re.I), "currency"),
    (re.compile(
        r"\b(?:grand|displayed|reported|printed|invoice|bill)\s+total\b|\bamount (?:due|payable)\b"
        r"|\btotal (?:of|for) (?:the )?(?:invoice|bill)\b", re.I,
    ), "displayed_total"),
    (re.compile(r"\bsubtotal\b", re.I), "subtotal"),
)


def rank_answer(query: str, candidates: list[dict]) -> dict:
    """Return only values or verbatim passages supported by the current candidates."""
    terms = _word_set(query)
    items = [Passage.from_candidate(row) for row in candidates if row.get("text")]
    if not terms or not items:
        return _result([], [])
    fields = defaultdict(list)
    for item in items:
        if item.kind.startswith("field:"):
            fields[item.kind.removeprefix("field:")].append(item)

    result = _interval_answer(query, terms, items)
    if result is not None:
        return result

    identifiers = set(IDENTIFIER.findall(query.casefold()))
    subjects = _locations(items)
    for pattern, key in GENERAL_FIELDS:
        if pattern.search(query):
            topic = identifiers | (terms & {"credit", "amendment", "discount", "debit", "revised", "adjustment"})
            value = _select(fields, (key,), topic, subjects)
            if value:
                return _result([f"“{_excerpt(item.text)}”" for item in value], value)

    result = _entity_answer(query, items, fields)
    if result is not None:
        return result

    ranked = []
    for offset, item in enumerate(items):
        if identifiers and not identifiers <= item.words | item.subject:
            continue
        direct = _matched(terms, item.words)
        all_matches = direct | _matched(terms, item.subject)
        if not direct or len(all_matches) < max(1, (len(terms) * 3 + 4) // 5):
            continue
        score = 3 * len(direct) + len(all_matches) + bool(item.kind in {"clause", "row", "handwriting"})
        ranked.append((score, -offset, item))
    ranked.sort(reverse=True, key=lambda row: row[:2])
    if not ranked:
        return _result([], [])
    best_score = ranked[0][0]
    passages = [item for score, _, item in ranked if score == best_score][:3]
    return _result([f"“{_excerpt(item.text)}”" for item in passages], passages)
