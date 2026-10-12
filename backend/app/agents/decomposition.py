"""
Query decomposition — schema-guided sub-question generation.

Input: user question + live Neo4j schema + tool capabilities
Output: ordered, dependency-aware sub-questions (Pydantic-validated)

This is research contribution #1: graph-schema-driven decomposition.
"""

from __future__ import annotations

import json
import re
from typing import List, Optional

from pydantic import BaseModel, Field

from app.config.settings import settings
from app.llm import stats as llm_stats
from app.llm.provider import get_llm_provider, parse_json_object
from app.models.retrieval import SubQuestion, ToolName
from app.utils.logging import get_logger

logger = get_logger(__name__)


# ── Pydantic model for LLM structured output ────────────────────────────────

class SubQuestionSpec(BaseModel):
    """Spec for a single sub-question produced by the decomposition LLM."""
    question: str = Field(..., description="The sub-question text")
    preferred_tool: str = Field(
        ...,
        description="Which tool to use: 'graph', 'vector', or 'vision'"
    )
    dependencies: List[int] = Field(
        default_factory=list,
        description="0-indexed positions of sub-questions this depends on"
    )
    reasoning: str = Field(
        default="",
        description="Brief explanation of why this tool was chosen"
    )


class DecompositionPlan(BaseModel):
    """Structured decomposition output from the LLM.

    Contains ordered sub-questions with tool hints and dependencies.
    """
    sub_questions: List[SubQuestionSpec] = Field(
        ..., min_length=1,
        description="Ordered list of sub-questions to answer the user's question"
    )


# Fix forward reference (still needed for nested model resolution)
DecompositionPlan.model_rebuild()


# ── Tool capability descriptions for the prompt ─────────────────────────────

TOOL_CAPABILITIES = """
Available Retrieval Tools:
1. GRAPH (graph) — Queries the Neo4j knowledge graph via Cypher.
   Best for: entity relationships (CEO, board members, competitors, suppliers),
   specific facts (revenue figures, filing dates), cross-company comparisons,
   and structured data that exists as graph relationships.

2. VECTOR (vector) — Semantic similarity search over SEC filing text chunks.
   Best for: detailed descriptions, risk factors, business strategies, MD&A analysis,
   lengthy narrative content, and questions requiring nuanced text understanding.

3. VISION (vision) — Analyzes charts, tables, and figures from filings.
   Best for: visual data interpretation, chart reading, table extraction.
   Note: Currently limited — most filings are HTML-based without extracted images.
   Only use when the question explicitly asks about a chart, figure, or visual.
"""


# ── Decomposition prompt ─────────────────────────────────────────────────────

_DECOMPOSITION_SYSTEM = (
    "You are an expert query decomposition agent for a financial knowledge graph system. "
    "Your job is to break down complex questions into ordered, dependency-aware sub-questions. "
    "Each sub-question should be answerable by exactly one tool. "
    "CRITICAL: Do NOT overly generalize or paraphrase the user's question. You MUST retain "
    "highly specific nouns, entities, risk categories, and domain terms from the original query "
    "(e.g., 'concentration', 'geographic', 'monopoly', 'TSMC', 'foundry'). "
    "You MUST respond with valid JSON matching the requested schema."
)


def _build_decomposition_prompt(
    question: str,
    schema_text: str,
) -> str:
    """Build the full decomposition prompt with schema and tool context."""
    return f"""Break down the following user question into sub-questions that can each be answered by one retrieval tool.

{schema_text}

{TOOL_CAPABILITIES}

User Question: {question}

Instructions:
1. Analyze what information is needed to fully answer the question.
2. Create sub-questions in logical order — earlier sub-questions should provide context for later ones.
3. For each sub-question, choose the BEST tool:

   USE "graph" WHEN the sub-question asks for:
   - Specific entity lookups: "Who is the CEO of X?", "What companies compete with Y?"
   - Relationship traversals: "Which companies are suppliers of Z?", "Who does Z's board include?"
   - Structured facts stored as graph properties: board members, executive names, filing dates.

   USE "vector" WHEN the sub-question asks for:
   - HOW a company describes, reports, discusses, or discloses something
   - Risk factors, business strategies, market analysis, competitive positioning
   - Financial performance narratives (revenue trends, growth drivers, segment analysis)
   - Acquisition integration details, restructuring plans, regulatory commentary
   - Any question about the CONTENT or TEXT of SEC filings
   - Any question using words like "describe", "report", "discuss", "mention", "strategy", "disclose"

   USE "vision" ONLY WHEN the question explicitly asks about a chart, figure, or visual.

   IMPORTANT — Supply Chain Direction:
   "Supply chain concentration" or "supply chain risk" means the companies that SUPPLY TO a given
   company (UPSTREAM = raw materials, components, manufacturing). This is NOT about the companies
   the given company sells TO (those are customers/distributors, downstream).
   When asked "what supply chain risks does <Company> disclose?", the sub-question should ask
   "What risks does <Company> disclose about its dependence on suppliers and contract manufacturers?"
   and use the VECTOR tool, since the answer is in the text of Item 1A Risk Factors.

   Use ONLY the companies named in the User Question. Never introduce another company.

   IMPORTANT: If the user question is purely about narrative content (descriptions, strategies,
   risk factors, performance commentary), do NOT create a graph sub-question just because entity
   names appear in the question. Use vector for the entire question or split into vector sub-questions.

   CRITICAL: Never drop key risk concepts, qualifiers, or domain terms from the user's original
   query. Words like "concentration", "geography", "geopolitics", "monopoly", "single-source",
   "Taiwan", "disruption" MUST appear in the sub-questions if the user used them. These terms
   control which SEC filing sections get matched.

4. Mark dependencies: if sub-question 3 needs results from sub-questions 0 and 1, set dependencies to [0, 1].
5. Keep sub-questions focused — each should ask ONE thing.
6. Usually 2-4 sub-questions are sufficient. Don't over-decompose simple questions.
7. For multi-hop questions (e.g., "Who leads X and what strategy do they report?"),
   the first sub-question should get the entity facts (graph), and the second should
   get the narrative content (vector) with a dependency on the first.
8. For risk-factor questions, ALWAYS generate at least 2 sub-questions to cover different
   aspects of the risk (e.g., supplier dependence AND geographic concentration).

Supply chain risk question pattern (<Company> stands for the company in the User Question):
User asks: "What risk factors did <Company> disclose about supply chain concentration?"
CORRECT decomposition (preserves "concentration" and splits into aspects):
  [0] "What does <Company>'s 10-K disclose about supply chain concentration risk and dependence on specific suppliers and foundries?" -> vector
  [1] "What does <Company>'s 10-K disclose about geographic concentration risk for its supply chain?" -> vector (depends on [0])
WRONG decomposition (drops "concentration", single vague question):
  [0] "What does <Company> disclose about dependence on manufacturers?" -> vector  <- TOO VAGUE, drops key terms


Respond with ONLY valid JSON in this shape (replace every <...> with content for the User Question):
```json
{{
  "sub_questions": [
    {{
      "question": "<first sub-question, naming the company from the User Question>",
      "preferred_tool": "<graph | vector | vision>",
      "dependencies": [],
      "reasoning": "<why this tool>"
    }},
    {{
      "question": "<next sub-question, if one is needed>",
      "preferred_tool": "<graph | vector | vision>",
      "dependencies": [0],
      "reasoning": "<why this tool>"
    }}
  ]
}}
```

Output ONLY the JSON object, no other text."""


# ── Schema grounding ──────────────────────────────────────────────────────────
# The LLM sees the live schema in its prompt, but a 7B model still routes
# "who sits on X's board?" to the graph when no board edges exist, and sends
# revenue or auditor questions to the graph because such relationship types
# exist — for only a few companies. This step makes the schema binding: a graph
# sub-question stays on the graph only if its topic maps to a relationship type
# in the LIVE schema that holds data for the companies it names. So the
# decomposition output provably depends on what the graph currently contains.

# (topic cue regexes, matched at a word start; relationship types that can answer it)
_GRAPH_TOPICS: List[tuple[tuple[str, ...], frozenset[str]]] = [
    (("ceos?", "chief executive", r"leads?\b", "led by", r"heads?\b", "headed by", "run by"),
     frozenset({"HAS_CEO"})),
    (("board", "director"), frozenset({"BOARD_MEMBER"})),
    (("executive", "officer", "cfo", "coo", "cto", "president", "leadership"),
     frozenset({"HAS_EXECUTIVE", "HAS_CEO"})),
    (("supplier", "supplies", "foundry", "foundries", "contract manufactur"), frozenset({"HAS_SUPPLIER"})),
    (("customer",), frozenset({"HAS_CUSTOMER"})),
    (("compet", "rival"), frozenset({"COMPETES_WITH"})),
    (("segment",), frozenset({"HAS_SEGMENT"})),
    (("product line", "product categor"), frozenset({"HAS_PRODUCT_LINE"})),
    (("acqui",), frozenset({"ACQUIRED"})),
    (("partner", "alliance"), frozenset({"PARTNER_OF"})),
    (("auditor", r"audits?\b", "audited", "audit firm", "accounting firm"), frozenset({"AUDITED_BY"})),
    (("revenue", "net sales", "income", "earnings", "margin", "profit", "cash flow", r"eps\b"),
     frozenset({"REPORTED_REVENUE", "REPORTED_METRIC"})),
]


def schema_relationship_types(schema_text: str) -> Optional[set[str]]:
    """Relationship types listed in a formatted live schema.

    None when the text carries no "Relationship Types:" line (schema unknown —
    grounding is skipped rather than guessing).
    """
    for line in schema_text.splitlines():
        if line.startswith("Relationship Types:"):
            value = line.split(":", 1)[1].strip()
            if value == "(none)":
                return set()
            return {t.strip() for t in value.split(",") if t.strip()}
    return None


def schema_relationship_coverage(schema_text: str) -> Optional[dict[str, set[str]]]:
    """Relationship type → tickers with data, from the schema's coverage block (None if absent)."""
    lines = schema_text.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith("Relationship Coverage"))
    except StopIteration:
        return None
    coverage: dict[str, set[str]] = {}
    for line in lines[start + 1:]:
        if not line.startswith("  ") or ":" not in line:
            break
        rel, tickers = line.strip().split(":", 1)
        tickers = tickers.strip()
        coverage[rel.strip()] = set() if tickers == "(none)" else {t.strip() for t in tickers.split(",") if t.strip()}
    return coverage


# Leadership lookups the graph holds as versioned facts: "who is/was the CEO",
# "who serves on the board", "do X and Y share directors". Narrative phrasing
# ("how does X describe its board's oversight") stays with vector search.
_LEADERSHIP_RELS = frozenset({"HAS_CEO", "BOARD_MEMBER", "HAS_EXECUTIVE"})
_WHO_LOOKUP = re.compile(
    r"\b(who|name the|list the|which (?:people|directors|executives|company)|what company|"
    r"overlap|in common|share|shared)\b"
)
_NARRATIVE = re.compile(r"\b(describe|discuss|disclose|explain|strategy|risk|oversight|compensation|policy)\b")


def _needed_relationships(question: str) -> set[str]:
    from app.tools.role_wording import match_role

    q = question.lower()
    needed: set[str] = set()
    for cues, rels in _GRAPH_TOPICS:
        # Cues match at a word start ("cto" must not match inside "directors")
        if any(re.search(rf"\b{cue}", q) for cue in cues):
            needed |= rels
    # Leadership roles however they are worded ("who runs X's finances" = the CFO)
    role = match_role(question)
    if role is not None:
        needed.add(role.rel_type)
    return needed


def _usable_relationships(
    question: str, candidates: set[str], rel_types: set[str], coverage: Optional[dict[str, set[str]]]
) -> set[str]:
    """Candidate relationship types the live graph holds — for every company the question names."""
    from app.tools.leadership_query import companies_in

    rels = candidates & rel_types
    tickers = set(companies_in(question))
    if coverage is not None and tickers:
        rels = {r for r in rels if tickers <= coverage.get(r, set())}
    return rels


def graph_can_answer(question: str, schema_text: str) -> bool:
    """Could the live graph answer this question at all?

    True when its topic maps to a relationship the schema holds data for (for
    the companies it names). Unknown schema → True (nothing to judge by).
    Used by routing and by escalation: a strategy or revenue question is never
    sent to the graph just because it scored low elsewhere.
    """
    rel_types = schema_relationship_types(schema_text)
    if rel_types is None:
        return True
    usable = _usable_relationships(
        question, _needed_relationships(question), rel_types, schema_relationship_coverage(schema_text)
    )
    return bool(usable)


def plain_text_question(question: str, schema_text: str) -> bool:
    """A question about one named company that only the filing text can answer.

    No leadership role, nothing the live graph holds for it, no chart: GRACE's
    decomposition, graph and escalation add nothing, so it goes to the plain
    retrieve-and-answer path (the baseline fallback).
    """
    from app.tools.leadership_query import companies_in, detect_intent
    from app.tools.vision_analysis_tool import is_chart_question

    if len(companies_in(question)) != 1 or detect_intent(question) is not None or is_chart_question(question):
        return False
    return not graph_can_answer(question, schema_text)


def ground_in_schema(sub_questions: List[SubQuestion], schema_text: str) -> List[SubQuestion]:
    """Bind routing to the live schema and its coverage.

    - A graph sub-question stays on the graph only if its topic maps to a
      relationship type in the live schema — and, when the schema reports
      coverage and the sub-question names companies, one that holds data for
      every company named. Otherwise it is rerouted to vector search (a topic
      the graph has no relationship for, e.g. "which firm audits X" with no
      audit edges for X, would only return an empty result).
    - A "who is the CEO / on the board" lookup the model sent to vector search is
      routed to the graph when the schema holds that relationship for the named
      companies (the graph has the versioned answer; filing text often names
      former leaders too).
    """
    rel_types = schema_relationship_types(schema_text)
    if rel_types is None:
        return sub_questions
    coverage = schema_relationship_coverage(schema_text)

    def usable(question: str, candidates: set[str]) -> set[str]:
        return _usable_relationships(question, candidates, rel_types, coverage)

    for sq in sub_questions:
        q = sq.question.lower()
        needed = _needed_relationships(sq.question)
        if sq.preferred_tool == ToolName.VECTOR_SEARCH:
            fact = _fact_lookup(sq.question)
            if fact is not None and usable(sq.question, {fact.rel_type}):
                logger.info("decomposition_routed_to_graph_by_schema", sq_id=sq.id, question=sq.question[:80],
                            relationships=[fact.rel_type], fact=fact.kind)
                sq.preferred_tool = ToolName.GRAPH_QUERY
                continue
            leadership = usable(sq.question, needed & _LEADERSHIP_RELS)
            if leadership and _WHO_LOOKUP.search(q) and not _NARRATIVE.search(q):
                logger.info(
                    "decomposition_routed_to_graph_by_schema",
                    sq_id=sq.id,
                    question=sq.question[:80],
                    relationships=sorted(leadership),
                )
                sq.preferred_tool = ToolName.GRAPH_QUERY
            continue
        if sq.preferred_tool != ToolName.GRAPH_QUERY:
            continue
        if needed and needed <= _RELATIONSHIP_RELS and _fact_lookup(sq.question) is None:
            # about a segment, customer, supplier or competitor, but asking how or why: the filing text
            logger.info("decomposition_rerouted_by_schema", sq_id=sq.id, question=sq.question[:80],
                        needed=sorted(needed), reason="a description, not a list")
            sq.preferred_tool = ToolName.VECTOR_SEARCH
            continue
        if not usable(sq.question, needed):
            logger.info(
                "decomposition_rerouted_by_schema",
                sq_id=sq.id,
                question=sq.question[:80],
                needed=sorted(needed),
                schema_relationships=sorted(rel_types),
            )
            sq.preferred_tool = ToolName.VECTOR_SEARCH
    return sub_questions


def scope_by_section(sub_questions: List[SubQuestion]) -> List[SubQuestion]:
    """Name the 10-K sections each text sub-question should be searched in first.

    Products, technology and strategy are described in Item 1 and MD&A, risks in Item 1A, what
    drove the results in MD&A, policies and tables in the notes (app/agents/section_scope.py).
    Graph and chart sub-questions are left alone; so is a text sub-question on no such topic.
    """
    from app.agents.section_scope import sections_for

    for sq in sub_questions:
        if sq.preferred_tool != ToolName.VECTOR_SEARCH or not settings.retrieval_section_scope:
            continue
        sq.sections = sections_for(sq.question)
        if sq.sections:
            logger.info("decomposition_section_scope", sq_id=sq.id, question=sq.question[:80], sections=sq.sections)
    return sub_questions


def _fact_lookup(question: str):
    """The structured fact (a figure from the XBRL facts, an auditor of record) a question asks for.

    None for a "who …" question about people, a chart question, or one that asks why — the
    figure is in the facts, the explanation is in the filing text.
    """
    from app.tools.fact_lookup import NARRATIVE, detect_fact_intent
    from app.tools.vision_analysis_tool import is_chart_question

    q = question.lower()
    fact = detect_fact_intent(question)
    if fact is None or is_chart_question(question) or NARRATIVE.search(q) or _SAYS_ABOUT.search(q):
        return None
    if fact.kind == "financial" and re.search(r"\bwho\b", q):
        return None
    if fact.kind == "relationship" and _DESCRIBES.search(q):
        return None
    return fact


# "How does Micron's Cloud Memory Business Unit serve data center customers?" names a segment and
# customers but asks for a description: the list of segments or customers is not its answer
_DESCRIBES = re.compile(r"\bhow\s+(?!much\b|many\b|large\b|big\b)\w+|\bwhat (?:role|kind|type)s?\b|\bin what way")
_RELATIONSHIP_RELS = frozenset({"HAS_SEGMENT", "HAS_PRODUCT_LINE", "HAS_CUSTOMER", "HAS_SUPPLIER", "COMPETES_WITH"})


# "What does X say about … revenue": a passage is asked for, not a figure
_SAYS_ABOUT = re.compile(r"\b(?:say|says|said|state|states|describe|describes|discuss|discusses|mention|mentions)\b")


def _every_clause_asks_for_a_figure(question: str, fact) -> bool:
    """No part of the question asks for something else ("…, and what are its main products?").

    Clauses are split at "and" / ";" — after "research and development" and a pair of company
    names ("AMD and NVIDIA") have been set aside. Each must name a figure, a change or a share.
    """
    from app.tools.fact_lookup import _AUDITOR, _CONCEPT_CUES, _GROWTH, _SHARE_OF_REVENUE
    from app.tools.role_wording import _strip_companies

    if fact.kind == "auditor":
        cues = [_AUDITOR.pattern, r"\bfirm\b|\bchang\w+|\bsince\b|\bswitch\w*"]
    elif fact.kind == "relationship":
        from app.tools.relationship_lookup import _CUES, _MONEY

        cues = [cue for _, cue in _CUES] + [_GROWTH.pattern, _SHARE_OF_REVENUE.pattern, rf"\b(?:{_MONEY})"]
    else:
        cues = [cue for _, cue in _CONCEPT_CUES] + [_GROWTH.pattern, _SHARE_OF_REVENUE.pattern]
    text = _strip_companies(question).lower()
    text = re.sub(r"research (?:and|&) development", "r&d", text)
    text = re.sub(r"the company(?:\s*,\s*and\s+|\s+and\s+|\s+or\s+|\s*,\s*)the company", "the companies", text)
    clauses = [c for c in re.split(r"\band\b|;", text) if c.strip(" ,?.")]
    return all(any(re.search(cue, clause) for cue in cues) for clause in clauses)


def keep_fact_lookup_whole(
    question: str, sub_questions: List[SubQuestion], schema_text: str
) -> List[SubQuestion]:
    """One graph sub-question, worded as asked, for a figure or auditor lookup.

    "How much did X spend on R&D in fiscal 2025, and what share of revenue was that?" is one
    lookup over the XBRL facts (the share is computed in code and stored next to the figure);
    so is a comparison of two companies' figures. Split by the model, the parts were reworded
    into text searches ("What do X's SEC filings disclose about …") and the stored figure was
    never read. A question that also asks why, or about a segment or a customer, is left to
    the decomposer: its figure part is routed here by ground_in_schema.
    """
    fact = _fact_lookup(question)
    rel_types = schema_relationship_types(schema_text)
    if fact is None or rel_types is None or question.count("?") > 1 or not _every_clause_asks_for_a_figure(question, fact):
        return sub_questions
    if not _usable_relationships(question, {fact.rel_type}, rel_types, schema_relationship_coverage(schema_text)):
        return sub_questions
    if len(sub_questions) == 1 and sub_questions[0].question == question \
            and sub_questions[0].preferred_tool == ToolName.GRAPH_QUERY:
        return sub_questions
    logger.info("decomposition_fact_lookup_single", question=question[:80], replaced=len(sub_questions),
                kind=fact.kind, concepts=fact.concepts, years=fact.years)
    return [SubQuestion(question=question, preferred_tool=ToolName.GRAPH_QUERY, order=0, status="pending")]


def _single_clause(question: str, overlap: bool = False) -> bool:
    """One question, not two joined by "and" or ";".

    In an overlap question ("Do AMD and Lam Research have a director in
    common?") the "and" between the two companies joins names, not clauses.
    """
    text = question
    if overlap:
        from app.tools.role_wording import _strip_companies

        text = re.sub(r"the company(?:\s*,\s*and\s+|\s+and\s+|\s*,\s*)the company", "the companies",
                      _strip_companies(question))
    return question.count("?") <= 1 and not re.search(r"\band\b|;", text)


def keep_role_lookup_whole(
    question: str, sub_questions: List[SubQuestion], schema_text: str
) -> List[SubQuestion]:
    """One graph sub-question, worded as asked, for a single-clause leadership lookup.

    - Person-anchored: "Who is the CFO of the company led by Timothy Archer?" is one
      query over the graph (anchor on the person, then read the asked role). Split in
      two, the second half names no one and cannot be answered on its own.
    - Reworded roles: the role is read from the question's own wording
      (app.tools.role_wording); the model's rewrite loses it — "Who runs Qualcomm's
      finances?" came back as "Who is the CEO of Qualcomm?".
    - Board overlap between two companies: one query compares both boards (and
      returns both board sizes as evidence that the lookup found them). Split into
      two board lists, the model had to compare the names itself and sometimes
      missed the shared director.
    Only for "who…" lookups (not why/how/describe questions about a leader), and only
    when the live schema holds the role's relationship for the companies named.
    """
    from app.tools.leadership_query import detect_intent

    rel_types = schema_relationship_types(schema_text) or set()
    intent = detect_intent(question)
    q = question.lower()
    overlap = bool(intent and intent.overlap and len(intent.tickers) == 2)
    single_clause = _single_clause(question, overlap)
    if (intent is None or not single_clause or not {"HAS_CEO", "HAS_EXECUTIVE"} <= rel_types
            or not (overlap or _WHO_LOOKUP.search(q)) or _NARRATIVE.search(q) or re.search(r"\b(why|how)\b", q)):
        return sub_questions
    if intent.anchor_name:
        pass        # the anchor clause identifies the company; the graph resolves it
    elif not _usable_relationships(question, {intent.rel_type}, rel_types, schema_relationship_coverage(schema_text)):
        return sub_questions
    if len(sub_questions) == 1 and sub_questions[0].question == question \
            and sub_questions[0].preferred_tool == ToolName.GRAPH_QUERY:
        return sub_questions
    logger.info("decomposition_role_lookup_single", question=question[:80], replaced=len(sub_questions),
                rel_type=intent.rel_type, title=intent.title_filter, overlap=overlap)
    return [SubQuestion(question=question, preferred_tool=ToolName.GRAPH_QUERY, order=0, status="pending")]


# Person-anchored questions were the first case of this rule
keep_person_anchored_whole = keep_role_lookup_whole


# Words that say nothing about a sub-question's topic
_NON_TOPIC = frozenset("""
a an the of in on at to for from by with and or its their it this that these those is are was were be been
what which who whom whose how when where why does did do has have had any all each both there
say says said disclose discloses disclosed disclosure report reports reported according filing filings
sec 10-k 10k proxy statement annual company companies corporation inc previous identified sub-question
question specific about describe
""".split())


# Paraphrases the decomposer uses for the same topic ("who leads X" → "who is X's CEO")
_TOPIC_SYNONYMS = {
    "lead": "ceo", "leads": "ceo", "led": "ceo", "leader": "ceo", "heads": "ceo", "head": "ceo",
    "runs": "ceo", "chief": "ceo", "executive": "ceo",
    "directors": "board", "director": "board",
    "auditor": "audit", "auditors": "audit", "audits": "audit", "audited": "audit", "accounting": "audit",
    "sales": "revenue", "revenues": "revenue",
}


def _topic_stems(text: str) -> set[str]:
    """Five-letter stems of a text's content words, company names excluded."""
    from app.tools.leadership_query import _companies

    alias_words = {w for c in _companies() for a in c.aliases for w in re.findall(r"[a-z0-9&-]+", a.lower())}
    words = re.findall(r"[a-z][a-z0-9&-]+", text.lower())
    return {
        _TOPIC_SYNONYMS.get(w, w)[:5] for w in words
        if w not in _NON_TOPIC and w not in alias_words and len(w) > 2
    }


def keep_narrative_whole(
    question: str, sub_questions: List[SubQuestion], schema_text: str
) -> List[SubQuestion]:
    """One text sub-question for a "why / how / strategy" question about one company.

    Such a question is one ask; split by a 7B model it drifts toward the
    prompt's worked example (supply-chain risk): "…become the dominant
    supplier for data centers?" came back as two supplier sub-questions and
    one strategy one, and the strategy evidence was crowded out. Retrieval
    handles the whole question (with filing-language expansion). Questions
    about several companies, charts, or graph facts are still decomposed.
    """
    from app.tools.leadership_query import companies_in, detect_intent
    from app.tools.vector_search_tool import _NARRATIVE_Q
    from app.tools.vision_analysis_tool import is_chart_question

    if (
        len(sub_questions) <= 1
        or len(companies_in(question)) > 1
        or question.count("?") > 1
        or not _NARRATIVE_Q.search(question)
        or is_chart_question(question)
        # A leadership part ("who is the CEO, and why…") still needs its own graph step
        or detect_intent(question) is not None
    ):
        return sub_questions
    logger.info("decomposition_narrative_single", question=question[:80], replaced=len(sub_questions))
    return [SubQuestion(question=question, preferred_tool=ToolName.VECTOR_SEARCH, order=0, status="pending")]


def drop_leaked_sub_questions(question: str, sub_questions: List[SubQuestion]) -> List[SubQuestion]:
    """Remove sub-questions copied from prompt examples instead of the user's question.

    A sub-question naming a known company the user never mentioned, or still
    containing a "<placeholder>", is a template leak (a real run answered an
    Applied Materials question with "Who is the CEO of NVIDIA Corporation?").
    If nothing survives, the original question becomes the only sub-question.
    """
    from app.tools.leadership_query import companies_in

    asked = set(companies_in(question))
    q_topic = _topic_stems(question)
    kept: List[SubQuestion] = []
    for sq in sub_questions:
        named = set(companies_in(sq.question))
        placeholder = "<" in sq.question and ">" in sq.question
        # Only when the user named companies can another company be "foreign" — an open
        # question ("which of these companies…") may legitimately introduce names
        foreign = bool(asked) and bool(named - asked)
        # Topic leak: nothing the sub-question is about appears in the user's question
        # (a stock-graph question decomposed into the prompt example's supply-chain questions)
        sq_topic = _topic_stems(sq.question)
        off_topic = bool(q_topic) and bool(sq_topic) and not (sq_topic & q_topic)
        if placeholder or foreign or off_topic:
            logger.warning("decomposition_leak_dropped", question=sq.question[:80], asked=sorted(asked),
                           named=sorted(named), off_topic=off_topic)
            continue
        kept.append(sq)
    if not kept:
        return [SubQuestion(question=question, preferred_tool=ToolName.VECTOR_SEARCH, order=0)]
    kept_ids = {sq.id for sq in kept}
    for i, sq in enumerate(kept):
        sq.order = i
        sq.dependencies = [d for d in sq.dependencies if d in kept_ids]
    return kept


def _normalize_tool_name(raw: str) -> ToolName:
    """Normalize LLM tool name output to ToolName enum."""
    raw_lower = raw.strip().lower()
    mapping = {
        "graph": ToolName.GRAPH_QUERY,
        "graph_query": ToolName.GRAPH_QUERY,
        "cypher": ToolName.GRAPH_QUERY,
        "neo4j": ToolName.GRAPH_QUERY,
        "vector": ToolName.VECTOR_SEARCH,
        "vector_search": ToolName.VECTOR_SEARCH,
        "semantic": ToolName.VECTOR_SEARCH,
        "search": ToolName.VECTOR_SEARCH,
        "vision": ToolName.VISION_ANALYSIS,
        "vision_analysis": ToolName.VISION_ANALYSIS,
        "visual": ToolName.VISION_ANALYSIS,
        "image": ToolName.VISION_ANALYSIS,
        "chart": ToolName.VISION_ANALYSIS,
    }
    return mapping.get(raw_lower, ToolName.VECTOR_SEARCH)


async def decompose_question(
    question: str,
    schema_text: str,
) -> List[SubQuestion]:
    """Decompose a user question into ordered, dependency-aware sub-questions.

    Uses the LLM with the live graph schema and tool capabilities
    to produce structured, Pydantic-validated sub-questions.

    Args:
        question: The user's original question
        schema_text: Formatted live Neo4j schema string

    Returns:
        List of SubQuestion objects ready for execution

    Raises:
        ValueError: If decomposition fails after retry
    """
    llm = get_llm_provider()
    prompt = _build_decomposition_prompt(question, schema_text)

    for attempt in range(2):  # Retry once on failure
        try:
            cut_before = llm_stats.STATS.truncated
            raw_response = await llm.generate(
                prompt=prompt,
                system_prompt=_DECOMPOSITION_SYSTEM,
                temperature=0.1,
                max_tokens=settings.ollama_decompose_max_tokens,
                format="json",
                attempt=attempt,
            )
            if llm_stats.STATS.truncated > cut_before:
                # Cut off at the token limit: "repairing" it once yielded the sub-question
                # "Who is the CEO of Lisa Su?". A plan is complete or it is retried.
                raise ValueError("decomposition output was cut off at the token limit")

            # Parse (fences / chatter stripped, damaged JSON repaired) and validate
            parsed, how = parse_json_object(raw_response)
            plan = DecompositionPlan.model_validate(parsed)
            llm_stats.record_json("retried_ok" if attempt else ("ok" if how == "ok" else "repaired"))

            # Convert to SubQuestion models
            sub_questions: List[SubQuestion] = []
            for i, spec in enumerate(plan.sub_questions):
                # Map dependency indices to sub-question IDs
                sq = SubQuestion(
                    question=spec.question,
                    preferred_tool=_normalize_tool_name(spec.preferred_tool),
                    dependencies=[],  # Will be resolved after all IDs are assigned
                    order=i,
                    status="pending",
                )
                sub_questions.append(sq)

            # Now resolve dependency references (index → ID)
            for i, spec in enumerate(plan.sub_questions):
                for dep_idx in spec.dependencies:
                    if 0 <= dep_idx < len(sub_questions) and dep_idx != i:
                        sub_questions[i].dependencies.append(
                            sub_questions[dep_idx].id
                        )

            sub_questions = drop_leaked_sub_questions(question, sub_questions)
            sub_questions = keep_role_lookup_whole(question, sub_questions, schema_text)
            sub_questions = keep_fact_lookup_whole(question, sub_questions, schema_text)
            sub_questions = keep_narrative_whole(question, sub_questions, schema_text)
            sub_questions = scope_by_section(ground_in_schema(sub_questions, schema_text))
            if not settings.vision_enabled:
                # Ablation (no vision): chart questions fall back to the filing text
                for sq in sub_questions:
                    if sq.preferred_tool == ToolName.VISION_ANALYSIS:
                        sq.preferred_tool = ToolName.VECTOR_SEARCH

            logger.info(
                "decomposition_complete",
                question=question[:80],
                sub_question_count=len(sub_questions),
                tools=[sq.preferred_tool.value for sq in sub_questions],
                attempt=attempt + 1,
            )

            return sub_questions

        except (json.JSONDecodeError, Exception) as e:
            logger.warning(
                "decomposition_failed",
                attempt=attempt + 1,
                error=str(e),
            )
            if attempt == 0:
                continue
            # Final attempt failed — the question as one sub-question, routed by the same
            # schema rules as any other (a leadership lookup still goes to the graph)
            llm_stats.record_json("failed")
            logger.warning("decomposition_fallback", question=question[:80])
            whole = [SubQuestion(question=question, preferred_tool=ToolName.VECTOR_SEARCH, dependencies=[],
                                 order=0, status="pending")]
            return scope_by_section(ground_in_schema(
                keep_fact_lookup_whole(question, keep_role_lookup_whole(question, whole, schema_text), schema_text),
                schema_text))

    # Should not reach here
    return [
        SubQuestion(
            question=question,
            preferred_tool=ToolName.VECTOR_SEARCH,
            dependencies=[],
            order=0,
            status="pending",
        )
    ]
