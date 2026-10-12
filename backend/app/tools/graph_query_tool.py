"""
Graph query tool — NL sub-question → validated Cypher → results.

Never executes unvalidated/unsafe Cypher. Returns ToolResult with
entities, relationships, and provenance.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional

from app.graph.neo4j_client import neo4j_client
from app.llm.provider import get_llm_provider
from app.models.retrieval import SourceReference, ToolName, ToolResult
from app.tools.company_status import filings_through
from app.tools.fact_lookup import detect_fact_intent, fact_query, fact_records
from app.tools.leadership_query import companies_in, detect_intent, leadership_cypher
from app.tools.schema_tool import fetch_live_schema, format_schema_for_prompt
from app.utils.logging import get_logger

logger = get_logger(__name__)

# ── Cypher Safety ────────────────────────────────────────────────────────────

# Keywords that indicate a write/mutation operation — NEVER allow these
_DANGEROUS_KEYWORDS = [
    "CREATE", "MERGE", "DELETE", "DETACH DELETE", "SET", "REMOVE",
    "DROP", "CALL dbms", "LOAD CSV", "FOREACH", "CALL apoc",
]

# Compiled regex for fast checking (case-insensitive, word boundary)
_DANGEROUS_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(kw) for kw in _DANGEROUS_KEYWORDS) + r")\b",
    re.IGNORECASE,
)

DEFAULT_RESULT_LIMIT = 25


class CypherValidationError(Exception):
    """Raised when generated Cypher fails safety validation."""
    pass


def validate_cypher(cypher: str) -> str:
    """Validate that a Cypher query is safe for read-only execution.

    Checks for:
    1. Mutation keywords (CREATE, MERGE, DELETE, SET, etc.)
    2. Missing LIMIT clause (auto-appends one)
    3. Empty query

    Args:
        cypher: Raw Cypher query string

    Returns:
        Validated (and possibly amended) Cypher query

    Raises:
        CypherValidationError: If the query contains unsafe operations
    """
    if not cypher or not cypher.strip():
        raise CypherValidationError("Empty Cypher query")

    stripped = cypher.strip().rstrip(";")

    # Check for dangerous mutation keywords
    match = _DANGEROUS_PATTERN.search(stripped)
    if match:
        raise CypherValidationError(
            f"Cypher contains forbidden mutation keyword: '{match.group()}'. "
            "Only read-only queries (MATCH, RETURN, WITH, WHERE, ORDER BY, LIMIT) are allowed."
        )

    # Ensure LIMIT is present to prevent memory flooding
    if not re.search(r"\bLIMIT\b", stripped, re.IGNORECASE):
        stripped += f"\nLIMIT {DEFAULT_RESULT_LIMIT}"

    return stripped


# ── Cypher Sanitizer ─────────────────────────────────────────────────────────

# Detects the invalid pattern: {toLower(name) : 'value'} or {toLower(name): 'value'}
# LLMs commonly generate this — it's invalid Cypher syntax.
_INVALID_FUNCTION_PROP_PATTERN = re.compile(
    r"\{(\w+)\s*\(\s*(\w+)\s*\)\s*[=:]\s*(['\"].*?['\"])\s*\}",
    re.IGNORECASE,
)

# Also handle the case where node alias is missing: just a bare {toLower(name): 'x'}
# This regex handles: (n:Label {toLower(propName) : 'value'})
# and converts to:   (n:Label) WHERE toLower(alias.propName) = 'value'
_MATCH_WITH_FUNC_PROP = re.compile(
    r"(\([a-zA-Z_][a-zA-Z0-9_]*(?::[\w]+)?)\s*\{(\w+)\s*\(\s*(\w+)\s*\)\s*[=:]\s*(['\"][^'\"]*['\"])\s*\}",
    re.IGNORECASE,
)


def _sanitize_cypher(cypher: str) -> str:
    """Auto-correct common LLM Cypher generation mistakes.

    Specifically handles the invalid pattern of using function calls
    inside property map syntax:
        INVALID:  MATCH (n:Company {toLower(name): 'nvidia'})
        VALID:    MATCH (n:Company) WHERE toLower(n.name) = 'nvidia'

    Args:
        cypher: Raw LLM-generated Cypher string

    Returns:
        Sanitized Cypher with WHERE clauses replacing invalid property maps
    """
    lines = cypher.split("\n")
    result_lines = []
    where_clauses: list[str] = []

    for line in lines:
        # Find all occurrences of invalid function-in-property-map patterns
        # Pattern: (alias:Label {func(prop): 'value'}) or (alias:Label {func(prop) : 'value'})
        modified_line = line

        # Match pattern: (alias:Label {toLower(name) : 'value'}) or (alias:Label {toLower(name) CONTAINS 'value'})
        prop_match = re.search(
            r"\(([a-zA-Z_][a-zA-Z0-9_]*)(?::[\w]+)?\s*\{(\w+)\s*\(\s*(\w+)\s*\)\s*([=:]|CONTAINS)\s*(['\"][^'\"]*['\"])\s*\}",
            line,
            re.IGNORECASE,
        )

        if prop_match:
            node_alias = prop_match.group(1)
            func_name = prop_match.group(2)   # e.g., "toLower"
            prop_name = prop_match.group(3)   # e.g., "name"
            operator = prop_match.group(4)    # e.g., "=", ":", or "CONTAINS"
            if operator == ":":
                operator = "="
            value = prop_match.group(5)       # e.g., "'nvidia'"

            # Remove the {func(prop) op value} part from the node match
            invalid_block = prop_match.group(0)
            # Rebuild without the property block
            clean_node = re.sub(
                r"\s*\{" + re.escape(func_name) + r"\s*\(\s*" + re.escape(prop_name) + r"\s*\)\s*" + operator + r"?\s*" + re.escape(value) + r"\s*\}",
                "",
                invalid_block,
                flags=re.IGNORECASE,
            )
            modified_line = line.replace(invalid_block, clean_node)

            # Collect the WHERE condition
            where_clauses.append(
                f"{func_name}({node_alias}.{prop_name}) {operator} {value}"
            )

        # Fix deprecated Neo4j syntax for multiple relationship types
        # e.g., [:SUPPLIES|:CUSTOMER_OF] -> [:SUPPLIES|CUSTOMER_OF]
        modified_line = re.sub(r'\|:\s*', '|', modified_line)

        result_lines.append(modified_line)

    # If we found any invalid patterns, inject a WHERE clause
    if where_clauses:
        # Find the right place to inject — after the last MATCH line, before RETURN
        final_query = "\n".join(result_lines)

        # Check if there's already a WHERE clause
        if re.search(r"\bWHERE\b", final_query, re.IGNORECASE):
            # Append conditions with AND
            final_query = re.sub(
                r"\bWHERE\b",
                "WHERE " + " AND ".join(where_clauses) + "\nAND ",
                final_query,
                count=1,
                flags=re.IGNORECASE,
            )
        else:
            # Find position to inject WHERE — after the last MATCH line
            match_positions = [m.start() for m in re.finditer(r"\bMATCH\b", final_query, re.IGNORECASE)]
            if match_positions:
                # Find end of the last MATCH line
                last_match_pos = match_positions[-1]
                newline_after = final_query.find("\n", last_match_pos)
                if newline_after == -1:
                    final_query += "\nWHERE " + " AND ".join(where_clauses)
                else:
                    final_query = (
                        final_query[:newline_after]
                        + "\nWHERE " + " AND ".join(where_clauses)
                        + final_query[newline_after:]
                    )
            else:
                final_query += "\nWHERE " + " AND ".join(where_clauses)

        logger.info(
            "cypher_sanitized",
            where_clauses=where_clauses,
            original_issue="function_in_property_map",
        )
        return final_query

    return "\n".join(result_lines)


def _cypher_company_leak(question: str, cypher: str) -> Optional[str]:
    """Describe a company/placeholder the Cypher uses that the question doesn't, else None."""
    if re.search(r"<[A-Za-z ]+>", cypher):
        return "a placeholder from the prompt"
    asked = set(companies_in(question))
    if not asked:
        return None
    foreign = set(companies_in(cypher)) - asked
    # Cypher writes names in lower case ('nvidia'); companies_in matches names in any case
    return ", ".join(sorted(foreign)) if foreign else None


def _bind_unbound_relationship(cypher: str) -> str:
    """Bind a relationship variable the query uses but never declared.

    The local model writes `MATCH (c)-[:HAS_CEO]->(p) RETURN r.valid_from`, which
    Neo4j rejects (`r` not defined). When exactly one relationship pattern is
    unnamed, name it after the variable the RETURN/WHERE uses.
    """
    used = set(re.findall(r"\b(r\d*)\.[a-zA-Z_]", cypher))
    for var in sorted(used):
        if re.search(rf"\[\s*{var}\s*[:\]]", cypher):
            continue  # already bound
        unnamed = re.findall(r"\[\s*:", cypher)
        if len(unnamed) != 1:
            continue  # ambiguous — leave it for validation to report
        cypher = re.sub(r"\[\s*:", f"[{var}:", cypher, count=1)
        logger.info("cypher_bound_relationship_variable", variable=var)
    return cypher


def _uses_unknown_properties(
    cypher: str,
    schema: Any,
) -> List[str]:
    """Return a list of `.propName` references in the Cypher that are NOT in the schema.

    Used to short-circuit execution before hitting Neo4j with a query that
    will silently return 0 rows because of an invented property name.
    Returns an empty list (no unknown props) when schema has no property info
    so we don't false-positive block legitimate queries.
    """
    if schema is None:
        return []
    node_props = getattr(schema, "node_properties", {}) or {}
    rel_props = getattr(schema, "relationship_properties", {}) or {}

    # If we have no property data at all, don't block — schema introspection may
    # have failed gracefully, and blocking would break every query.
    if not node_props and not rel_props:
        return []

    known: set[str] = set()
    for props in node_props.values():
        known.update(props)
    for props in rel_props.values():
        known.update(props)

    # Always allow universal safe properties
    known.update({"name", "id", "title", "type"})

    # Extract all .propName references from the Cypher (e.g. n.valid_from)
    referenced = set(re.findall(r"\.([a-zA-Z_][a-zA-Z0-9_]*)\b", cypher))
    unknown = sorted(referenced - known)
    return unknown


# ── Cypher Generation ────────────────────────────────────────────────────────

_CYPHER_GENERATION_SYSTEM = (
    "You are a Neo4j Cypher expert. Generate ONLY a valid read-only Cypher query. "
    "Never use CREATE, MERGE, DELETE, SET, or any mutation keyword. "
    "Always include a LIMIT clause. Return ONLY the Cypher query, no explanation. "
    "CRITICAL: Never use function calls inside property map syntax like {toLower(name): 'x'}. "
    "This is invalid Cypher. Instead, use a WHERE clause: WHERE toLower(n.name) CONTAINS 'x'. "
    "Use CONTAINS (not =) for entity name matching to handle full legal names (e.g. '<Company> Corporation')."
)


# Added to the prompt once the graph carries versioned leadership edges
# (app/graph/temporal.py). Leadership edges hang off one canonical Company
# node per ticker, so matching by ticker avoids the noisy duplicate nodes.
_TEMPORAL_RULES = [
    "Leadership relationships (HAS_CEO, HAS_EXECUTIVE, BOARD_MEMBER) are time-versioned:",
    "  r.valid_from = date of the filing that first reported the role,",
    "  r.valid_to   = date of the filing that no longer reported it (null = still current),",
    "  r.source_document_id = the filing that reported it.",
    "- Match companies on the canonical node by ticker or name: "
    "WHERE c.ticker = '<TICKER>' OR toLower(c.name) CONTAINS '<company>'",
    "- CURRENT role holders: add WHERE r.valid_to IS NULL.",
    "- HISTORY / 'earlier vs now' / 'who was' questions: do NOT filter on valid_to; "
    "RETURN r.valid_from, r.valid_to and ORDER BY r.valid_from.",
    "- Always RETURN r.valid_from AS valid_from, r.valid_to AS valid_to, "
    "r.source_document_id AS source_document_id for leadership questions.",
    "",
    "Example: Who is <Company>'s CEO now?",
    "  MATCH (c:Company)-[r:HAS_CEO]->(p:Person) WHERE c.ticker = '<TICKER>' AND r.valid_to IS NULL",
    "  RETURN c.name AS company, p.name AS ceo, r.valid_from AS valid_from, r.valid_to AS valid_to,",
    "         r.source_document_id AS source_document_id LIMIT 5",
    "",
    "Example: How did <Company>'s CEO change over time?",
    "  MATCH (c:Company)-[r:HAS_CEO]->(p:Person) WHERE c.ticker = '<TICKER>'",
    "  RETURN p.name AS ceo, r.valid_from AS valid_from, r.valid_to AS valid_to,",
    "         r.interim AS interim, r.source_document_id AS source_document_id",
    "  ORDER BY r.valid_from LIMIT 25",
    "",
    "Example: Which people sit on the boards of both <Company A> and <Company B>?",
    "  MATCH (a:Company)-[r1:BOARD_MEMBER]->(p:Person)<-[r2:BOARD_MEMBER]-(b:Company)",
    "  WHERE a.ticker = '<TICKER A>' AND b.ticker = '<TICKER B>' AND r1.valid_to IS NULL AND r2.valid_to IS NULL",
    "  RETURN p.name AS shared_director LIMIT 25",
    "",
]


def _build_cypher_prompt(question: str, schema_text: str, context: str = "") -> str:
    """Build the LLM prompt for Cypher generation."""
    parts = [
        "Generate a Cypher query to answer the following question.",
        "",
        schema_text,
        "",
        f"Question: {question}",
    ]
    if context:
        parts.append(f"\nAdditional context from prior sub-questions:\n{context}")
    parts.extend([
        "",
        "Rules:",
        "- Use ONLY node labels and relationship types that appear in the schema above.",
        "- ALWAYS use WHERE clause for filtering — NEVER use functions inside property map {}.",
        "  WRONG:  MATCH (n:Company {toLower(name): '<company>'})  <- INVALID, will crash",
        "  CORRECT: MATCH (n:Company) WHERE toLower(n.name) CONTAINS '<company>'  <- VALID",
        "- For entity name matching, use CONTAINS instead of = for robustness.",
        "  Reason: entities may be stored as '<Company> Corporation' not just '<company>'.",
        "  Example: WHERE toLower(c.name) CONTAINS '<company>'",
        "- Always include a LIMIT clause (max 25 results).",
        "- Return meaningful properties (n.name, n.title, etc.), not just node IDs.",
        "- Use ONLY the property names listed in the schema above. NEVER invent property names "
        "(e.g. 'start_date', 'end_date') that are not explicitly listed for that label/relationship.",
        "",
    ])
    if "valid_from" in schema_text:
        parts.extend(_TEMPORAL_RULES)
    parts.extend([
        "CRITICAL — Relationship Direction Rules:",
        "  The SUPPLIES relationship means: (Supplier)-[:SUPPLIES]->(Client)",
        "  To find who SUPPLIES a company:  MATCH (supplier)-[:SUPPLIES]->(target) WHERE target.name = ...",
        "  To find who a company SUPPLIES TO: MATCH (target)-[:SUPPLIES]->(customer) WHERE target.name = ...",
        "",
        "  The CUSTOMER_OF relationship means: (Customer)-[:CUSTOMER_OF]->(Vendor)",
        "  To find customers OF a company: MATCH (cust)-[:CUSTOMER_OF]->(target) WHERE target.name = ...",
        "",
        "  Common mistake: When asked 'who are <Company>'s suppliers?' or 'who supplies <Company>?', do NOT write:",
        "    MATCH (n:Company)-[:SUPPLIES]->(s) WHERE n.name = '<Company>'  <- WRONG! This finds <Company>'s customers!",
        "    MATCH (n:Company)<-[:CUSTOMER_OF]-(s) WHERE n.name = '<Company>'  <- WRONG! This also finds <Company>'s customers!",
        "  Instead you MUST write:",
        "    MATCH (s:Company)-[:SUPPLIES]->(n:Company) WHERE toLower(n.name) CONTAINS '<company>'  <- CORRECT!",
        "",
        "Example of a correct query:",
        "  MATCH (c:Company) WHERE toLower(c.name) CONTAINS '<company>'",
        "  MATCH (c)-[:HAS_CEO]->(p:Person)",
        "  RETURN c.name AS company, p.name AS ceo",
        "  LIMIT 10",
        "",
        "Example: Find suppliers of <Company>:",
        "  MATCH (s:Company)-[:SUPPLIES]->(c:Company) WHERE toLower(c.name) CONTAINS '<company>'",
        "  RETURN s.name AS supplier, c.name AS client",
        "  LIMIT 25",
        "",
        "<Company>, <company> and <TICKER> above are placeholders: use ONLY the company in the Question.",
        "Respond with ONLY the Cypher query, nothing else.",
    ])
    return "\n".join(parts)



# Leadership edges are dated by filings, not by events: valid_from is the date of the first
# filing that reported the fact, valid_to the date of the first filing that no longer did. The
# evidence text names the dates that way, so an answer cannot present them as the dates a
# person started or left ("served from 2025-01-31 to 2025-03-27" was judged wrong, rightly).
# One field per row carries both: "reported_in_filings: from 2025-01-31 to 2025-03-27", followed by
# "status: current" or "status: earlier" so a "then vs now" question needs no date arithmetic.
# A company whose filings stop at a known event (company_status.py: Skyworks and Qorvo, merged
# 2026-10-05) has no "latest filing" that stands for the present: its open facts read
# "from 2025-03-28 through 2026-04-03", the date of its last filing in the corpus.
VALIDITY_KEYS = ("valid_from", "valid_to")
LATEST_FILING = "the latest filing"
FILING_DATES_NOTE = (
    "Note: dates are filing dates (when filings reported each fact), not the dates a person started or left."
)


def _filing_dates(record: Dict[str, Any]) -> List[str]:
    """The row's validity columns as evidence text: when filings reported the fact, and whether they still do."""
    start, end = record.get("valid_from"), record.get("valid_to")
    through = filings_through(record.get("company")) if end is None else None
    if through and "valid_from" in record and "valid_to" in record:
        return [f"reported_in_filings: from {start} through {through}",
                f"status: reported through {through} (the company's last filing in the corpus)"]
    if "valid_from" in record and "valid_to" in record:
        return [f"reported_in_filings: from {start} to {end if end is not None else LATEST_FILING}",
                "status: current" if end is None else "status: earlier (no longer reported)"]
    if "valid_from" in record:
        return [f"reported_in_filings: from {start}"]
    return [f"reported_in_filings: until {end}"]


def _records_to_text(records: List[Dict[str, Any]]) -> str:
    """Convert Neo4j result records into a readable text summary."""
    if not records:
        return "No results found in the knowledge graph."

    lines = []
    dated = False
    for i, record in enumerate(records, 1):
        parts = []
        placed = False
        for key, value in record.items():
            if isinstance(value, dict):
                # Neo4j node — extract useful properties
                name = value.get("name", value.get("id", str(value)))
                parts.append(f"{key}: {name}")
            elif key in VALIDITY_KEYS:
                dated = True
                if not placed:          # both columns become one field, where the first one stood
                    parts.extend(_filing_dates(record))
                    placed = True
            elif key == "joined":
                dated = True
                parts.append(f"first_reported_in_filing_dated: {value}")
            else:
                parts.append(f"{key}: {value}")
        lines.append(f"  {i}. {', '.join(parts)}")

    head = f"Found {len(records)} result(s):\n" + (FILING_DATES_NOTE + "\n" if dated else "")
    return head + "\n".join(lines)


def _extract_source_refs(
    records: List[Dict[str, Any]],
    cypher: str,
) -> List[SourceReference]:
    """Extract provenance SourceReferences from graph query results."""
    refs = []
    for record in records:
        node_ids = []
        relationship = ""
        document_id = ""
        page = 0

        for key, value in record.items():
            if isinstance(value, dict):
                # Node-like result
                if "id" in value:
                    node_ids.append(str(value["id"]))
                elif "name" in value:
                    node_ids.append(str(value["name"]))
                if "source_document" in value:
                    document_id = str(value["source_document"])
                if "page" in value:
                    page = int(value.get("page", 0))
            elif key in ("relationship", "rel_type", "type"):
                relationship = str(value)

        refs.append(
            SourceReference(
                source_type="graph_relationship",
                document_id=document_id,
                node_ids=node_ids if node_ids else None,
                relationship=relationship or None,
                page=page,
            )
        )

    return refs


# What the rows of a fact lookup are, said once above them (like FILING_DATES_NOTE for leadership rows)
FACT_NOTES = {
    "financial": ("Note: annual figures from SEC XBRL for the company's own fiscal year; 'period' is the fiscal "
                  "year covered. Every figure, change and percentage was computed in code: copy them as written."),
    "auditor": "Note: the auditor of record of each fiscal year, from the signature of the 10-K's audit report.",
    "relationship": ("Note: as reported in each company's own annual report (Form 10-K) for the fiscal year shown. "
                     "Revenue and percentage figures are the company's XBRL-tagged values, formatted in code: copy "
                     "them as written. A list is what the filing names, not necessarily everyone."),
}
_FACT_SUBJECTS = ("metric", "auditor", "segment", "product_line", "customer", "supplier", "competitor")


def _fact_source_refs(records: List[Dict[str, Any]], rel_type: str) -> List[SourceReference]:
    """One reference per fact row: the filing it comes from (when it is in the corpus) and what it states."""
    refs = []
    for record in records:
        subject = next((record[k] for k in _FACT_SUBJECTS if record.get(k)), None)
        if not subject:
            continue                         # a comparison or summary row made from the rows above
        refs.append(SourceReference(
            source_type="graph_relationship", document_id=str(record.get("source_document_id") or ""),
            node_ids=[str(record.get("company")), str(subject)], relationship=rel_type))
    return refs


# ── Main Tool Entry Point ────────────────────────────────────────────────────

async def run_graph_query(
    question: str,
    context: str = "",
    schema_text: Optional[str] = None,
) -> ToolResult:
    """Execute a graph query tool call.

    Pipeline: NL question → LLM generates Cypher → validate → execute → ToolResult

    Args:
        question: The sub-question to answer via the knowledge graph
        context: Optional context from previously resolved sub-questions
        schema_text: Pre-formatted schema string (fetched if not provided)

    Returns:
        ToolResult with content, source_refs, confidence, and latency
    """
    start_time = time.time()

    try:
        # 1. Get schema if not provided
        _schema_obj = None
        if schema_text is None:
            _schema_obj = await fetch_live_schema()
            schema_text = format_schema_for_prompt(_schema_obj)

        # 2a. A figure from the SEC XBRL facts, or an auditor of record: a fixed query over the
        #     sourced facts. Every number in the evidence is formatted in code (fact_lookup.py);
        #     nothing is generated. "Who …" questions about people stay with the leadership path.
        fact = detect_fact_intent(question, context)
        if fact and fact.rel_type in schema_text and (
                fact.kind != "financial" or not re.search(r"\bwho\b", question, re.IGNORECASE)):
            fact_cypher, params = fact_query(fact)
            records = fact_records(await neo4j_client.execute_read(fact_cypher, params), fact)
            logger.info("fact_lookup", kind=fact.kind, tickers=fact.tickers, concepts=fact.concepts,
                        years=fact.years, span=fact.span, relation=fact.relation, reverse=fact.reverse,
                        rows=len(records))
            if records:
                head, _, rows = _records_to_text(records).partition("\n")
                return ToolResult(
                    content=f"{head}\n{FACT_NOTES[fact.kind]}\n{rows}",
                    source_refs=_fact_source_refs(records, fact.rel_type),
                    raw_confidence=0.9,
                    latency_ms=(time.time() - start_time) * 1000,
                    tool_name=ToolName.GRAPH_QUERY,
                    metadata={"cypher": " ".join(fact_cypher.split()), "result_count": len(records),
                              "fact_lookup": fact.kind},
                )

        # 2. Leadership questions about a known company use a tested template over
        #    the temporal graph; everything else gets LLM-generated Cypher
        #    A follow-up ("the CFO of the company identified in the previous
        #    sub-question") names no company: take it from the prior finding
        intent_question = question
        if not companies_in(question) and context:
            prior = companies_in(context)[:1]
            if prior:
                intent_question = f"{question} [{prior[0]}]"
        intent = detect_intent(intent_question)
        templated = leadership_cypher(intent_question) if intent else None
        if templated and intent and intent.rel_type in schema_text:
            raw_cypher = templated
            logger.info("cypher_from_template", question=question[:80], rel_type=intent.rel_type,
                        tickers=intent.tickers, history=intent.history, overlap=intent.overlap)
        else:
            llm = get_llm_provider()
            prompt = _build_cypher_prompt(question, schema_text, context)
            raw_cypher = await llm.generate(
                prompt=prompt,
                system_prompt=_CYPHER_GENERATION_SYSTEM,
                temperature=0.0,
                max_tokens=512,
            )

        # Clean up LLM output — strip markdown code fences
        cypher = raw_cypher.strip()
        if cypher.startswith("```"):
            lines = cypher.split("\n")
            cypher_lines = []
            in_block = False
            for line in lines:
                if line.strip().startswith("```"):
                    in_block = not in_block
                    continue
                if in_block:
                    cypher_lines.append(line)
            cypher = "\n".join(cypher_lines)
        cypher = cypher.strip()

        logger.info("cypher_generated", cypher=cypher, question=question[:80])

        # 3a. Sanitize — auto-correct known LLM Cypher mistakes
        cypher = _sanitize_cypher(cypher)
        cypher = _bind_unbound_relationship(cypher)

        # 3b. Validate — reject mutations, ensure LIMIT
        cypher = validate_cypher(cypher)
        logger.info("cypher_validated", cypher=cypher)

        # 3b'. Leak guard — Cypher about a company the question never named (or with a
        # leftover <placeholder>) was copied from an example; running it would answer
        # the wrong question with full confidence
        leak = _cypher_company_leak(question, cypher)
        if leak:
            logger.warning("cypher_company_leak", leak=leak, cypher=cypher[:200], question=question[:80])
            return ToolResult(
                content=f"Graph query skipped: the generated Cypher refers to {leak}, which the question does not ask about.",
                source_refs=[],
                raw_confidence=0.1,
                latency_ms=(time.time() - start_time) * 1000,
                tool_name=ToolName.GRAPH_QUERY,
                metadata={"skipped_reason": "company_leak", "cypher": cypher},
            )

        # 3c. Property guard — short-circuit before execution if Cypher references
        # property names that don't exist in the live schema (would return 0 rows silently).
        unknown_props = _uses_unknown_properties(cypher, _schema_obj)
        if unknown_props:
            logger.warning(
                "cypher_unknown_properties",
                unknown=unknown_props,
                cypher=cypher[:200],
            )
            latency_ms = (time.time() - start_time) * 1000
            return ToolResult(
                content=(
                    f"Graph query skipped: Cypher references property names "
                    f"{unknown_props} that do not exist in the schema. "
                    f"This would return 0 results silently."
                ),
                source_refs=[],
                raw_confidence=0.1,
                latency_ms=latency_ms,
                tool_name=ToolName.GRAPH_QUERY,
                metadata={"skipped_reason": "unknown_properties", "unknown": unknown_props},
            )

        # 4. Execute read-only query
        records = await neo4j_client.execute_read(cypher)
        logger.info("cypher_executed", result_count=len(records))

        # 5. Build ToolResult
        content = _records_to_text(records)
        source_refs = _extract_source_refs(records, cypher)

        # Confidence: based on whether we got meaningful results
        if not records:
            raw_confidence = 0.1
        elif len(records) == 1:
            raw_confidence = 0.75
        else:
            raw_confidence = min(0.95, 0.6 + 0.05 * len(records))

        latency_ms = (time.time() - start_time) * 1000

        return ToolResult(
            content=content,
            source_refs=source_refs,
            raw_confidence=raw_confidence,
            latency_ms=latency_ms,
            tool_name=ToolName.GRAPH_QUERY,
            metadata={
                "cypher": cypher,
                "result_count": len(records),
            },
        )

    except CypherValidationError as e:
        latency_ms = (time.time() - start_time) * 1000
        logger.error("cypher_validation_failed", error=str(e))
        return ToolResult(
            content=f"Graph query failed: {e}",
            source_refs=[],
            raw_confidence=0.0,
            latency_ms=latency_ms,
            tool_name=ToolName.GRAPH_QUERY,
            metadata={"error": str(e)},
        )

    except Exception as e:
        latency_ms = (time.time() - start_time) * 1000
        logger.error("graph_query_error", error=str(e))
        return ToolResult(
            content=f"Graph query error: {e}",
            source_refs=[],
            raw_confidence=0.0,
            latency_ms=latency_ms,
            tool_name=ToolName.GRAPH_QUERY,
            metadata={"error": str(e)},
        )
