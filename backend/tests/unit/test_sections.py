"""Section labels read from a filing's own headings (app/ingestion/sections.py)."""

from app.ingestion.sections import (
    COVER, find_10k_sections, find_proxy_sections, find_running_title_sections, label_filing, locate,
    reading_order, section_group,
)

RISK = "Our business is exposed to supply constraints and demand swings that could harm results. " * 12
BUSINESS = "We design analog and embedded chips for industrial and automotive customers worldwide. " * 12
MDA = "Revenue increased on higher shipments while gross margin fell on unfavourable product mix. " * 12
NOTES = "The Company recognises revenue when control of the product transfers to the customer. " * 300   # the long F-pages
CONTENTS = ["Item 1. Business 5", "Item 1A. Risk Factors 12", "Item 1B. Unresolved Staff Comments 30",
            "Item 2. Properties 31", "Item 3. Legal Proceedings 31", "Item 4. Mine Safety Disclosures 32",
            "Item 5. Market for Registrant’s Common Equity 33", "Item 7. Management’s Discussion and Analysis 35",
            "Item 8. Financial Statements and Supplementary Data 48", "Item 15. Exhibits 90"]
TEN_K = ["FORM 10-K", "Example Semiconductor, Inc.", "TABLE OF CONTENTS", *CONTENTS,
         "PART I", "Item 1. Business", BUSINESS,
         "For the risks of this strategy see", "Item 1A. Risk Factors", "of this report.",      # a linked reference
         "ITEM 1A.", "RISK FACTORS", RISK,                                                     # title on the next line
         "Item 7.", "M", "ANAGEMENT’S", "D", "ISCUSSION AND ANALYSIS", MDA,                    # small capitals
         "Item 8. Financial Statements and Supplementary Data", "The statements begin on page F-1.",
         "Item 15. Exhibits and Financial Statement Schedules", "The exhibits are listed in the index.",
         "Report of Independent Registered Public Accounting Firm", NOTES,
         "SIGNATURES", "Pursuant to the requirements of the Securities Exchange Act."]


def _pages(lines, size=3000, old="Preamble"):
    raw = "\n".join(lines)
    return [{"text": raw[i:i + size], "section": old} for i in range(0, len(raw), size)]


def _sections(lines):
    text, numbered, _ = reading_order(_pages(lines))
    return text, find_10k_sections(text, numbered)


def test_reading_order_restores_lines_cut_by_page_boundaries():
    text, lines, spans = reading_order(_pages(["Alpha  beta​ gamma", "", "Second line"], size=7))
    assert text == "Alpha beta gamma Second line"
    assert [line for _, line in lines] == ["Alpha beta gamma", "Second line"]
    assert spans[0][0] == 0 and spans[-1][1] == len(text)


def test_10k_items_are_found_past_the_contents_and_references():
    text, sections = _sections(TEN_K)
    labels = [label for _, label in sections]
    assert labels == ["Item 1 Business", "Item 1A Risk Factors", "Item 7 MD&A", "Item 8 Financial Statements",
                      "Item 15 Exhibits", "Item 8 Financial Statements", "Item 15 Exhibits"]
    starts = dict((label, pos) for pos, label in reversed(sections))            # first occurrence of each
    assert text[starts["Item 1 Business"]:].startswith("Item 1. Business We design")           # not the contents line
    assert text[starts["Item 1A Risk Factors"]:].startswith("ITEM 1A. RISK FACTORS Our business")   # not the reference
    assert text[starts["Item 7 MD&A"]:].startswith("Item 7. M ANAGEMENT")


def test_statements_printed_after_the_items_are_item_8_until_the_signatures():
    text, sections = _sections(TEN_K)
    appendix = [pos for pos, label in sections if label == "Item 8 Financial Statements"][1]
    assert text[appendix:].startswith("Report of Independent Registered Public Accounting Firm")
    closing = sections[-1]
    assert closing[1] == "Item 15 Exhibits" and text[closing[0]:].startswith("SIGNATURES")


def test_one_stray_early_mention_does_not_displace_the_real_headings():
    lines = ["PART I", "Item 7. Management’s Discussion and Analysis", "is where we discuss results.",
             "Item 1. Business", BUSINESS, "Item 1A. Risk Factors", RISK,
             "Item 7. Management’s Discussion and Analysis", MDA, "Item 8. Financial Statements", NOTES]
    text, sections = _sections(lines)
    assert [label for _, label in sections] == ["Item 1 Business", "Item 1A Risk Factors", "Item 7 MD&A",
                                                "Item 8 Financial Statements"]
    assert text[sections[2][0]:].startswith("Item 7. Management’s Discussion and Analysis Revenue increased")


def test_title_only_filing_is_labelled_from_its_page_footers():
    lines = ["Our Business", "3", "Risk Factors", "37", "Financial Statements", "54", "Supplemental Details", "110",
             "MD&A", "20",                                                                    # the contents page
             BUSINESS, "Our Business", "4", BUSINESS, "Our Business", "5",
             MDA, "see", "Risk Factors", "for more.", MDA, "MD&A", "21",                      # a link, not a footer
             RISK, "Risk Factors", "38",
             NOTES[:4000], "Notes to Consolidated Financial Statements", "60"]
    text, numbered, _ = reading_order(_pages(lines))
    sections = find_running_title_sections(numbered)
    assert [label for _, label in sections] == ["Item 1 Business", "Item 7 MD&A", "Item 1A Risk Factors",
                                                "Item 8 Financial Statements"]
    # a footer labels the page that ends at it: the MD&A section starts where the last business page ended
    assert text[sections[1][0]:].startswith("Our Business 5 Revenue increased")
    assert find_10k_sections(text, numbered) == sections                                      # used when no items are found


def test_proxy_sections_from_short_heading_lines():
    filler = "The Board met six times and each director attended the meetings of the committees served on. " * 8
    lines = ["NOTICE OF ANNUAL MEETING", filler,
             "Proposal 1: Election of Directors", filler, "Corporate Governance", filler,
             "The Nominating and Corporate Governance Committee met four times.", filler,     # a sentence, not a heading
             "PROPOSAL 3: APPROVAL OF THE 2026 EQUITY PLAN", filler,
             "Compensation Discussion and Analysis", filler, "Summary Compensation Table", filler,
             "Security Ownership of Certain Beneficial Owners and Management", filler,
             "APPENDIX A: NON-GAAP RECONCILIATIONS", filler]
    text, numbered, _ = reading_order(_pages(lines))
    assert [label for _, label in find_proxy_sections(text, numbered)] == [
        "Election of Directors", "Corporate Governance", "Other Proposals", "Compensation Discussion and Analysis",
        "Executive Compensation Tables", "Security Ownership", "Appendix"]


def test_chunks_are_found_again_and_labelled_whatever_order_they_were_cut_in():
    pages = _pages(TEN_K)
    text, _, spans = reading_order(pages)
    chunks = [   # out of reading order, as the first chunker left them
        {"chunk_id": "risk", "text": "ITEM 1A. RISK FACTORS " + RISK[:500], "section": "Preamble"},
        {"chunk_id": "cover", "text": "FORM 10-K Example Semiconductor, Inc. TABLE OF CONTENTS", "section": "Preamble"},
        {"chunk_id": "notes", "text": NOTES[5000:5600], "section": "Preamble"},
        {"chunk_id": "mda", "text": MDA[200:700], "section": "Preamble"},
        {"chunk_id": "lost", "text": "words that are nowhere in this filing at all, not once", "section": "Preamble"},
    ]
    out = label_filing(chunks, pages, "10-K")
    assert out["labels"] == {"risk": "Item 1A Risk Factors", "cover": COVER, "notes": "Item 8 Financial Statements",
                             "mda": "Item 7 MD&A", "lost": "Item 7 MD&A"}       # the unplaced chunk follows its neighbour
    assert out["unplaced"] == ["lost"]
    assert locate(MDA[200:700], text, [(0, len(text))]) is not None


def test_section_groups():
    assert [section_group(label) for label in ("Item 1 Business", "Item 1A Risk Factors", "Item 7 MD&A",
                                               "Item 8 Financial Statements", "Item 5 Market for Common Equity", COVER)] \
        == ["Item 1", "Item 1A", "Item 7", "Item 8", "Other", "Other"]
    assert section_group("Election of Directors") == "Board and governance"
    assert section_group("Summary of something unknown") == "Other"
