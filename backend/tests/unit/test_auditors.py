"""Auditor of record from a 10-K's audit report (app/graph/auditors.py): the wordings seen in the corpus."""

from app.graph.auditors import AUDIT_REPORT, find_auditor


def _chunk(text, cid="CH-1", section="Item 12 Security Ownership", parent=True):
    return {"chunk_id": cid, "text": text, "section": section, "is_parent": parent}


def test_signature_with_since_sentence_and_pcaob_id():
    found = find_auditor([
        _chunk("Auditor Firm Id: PCAOB ID 185 Auditor Name: KPMG LLP", cid="CH-0"),
        _chunk("audit effort over revenue. /s/ KPMG LLP We have served as the Company’s auditor since 2002. "
               "Irvine, California November 7, 2025", cid="CH-9"),
    ])
    assert (found["name"], found["auditor_since"], found["pcaob_id"]) == ("KPMG LLP", "2002", "185")
    assert found["chunk_id"] == "CH-9" and found["section"] == AUDIT_REPORT
    assert "/s/ KPMG LLP We have served as the Company’s auditor since 2002" in found["quote"]


def test_spaced_signature_and_repeated_firm_name():
    # Applied Materials: "/ S / KPMG LLP KPMG LLP We have served …"
    found = find_auditor([_chunk("over revenue / S / KPMG LLP KPMG LLP We have served as the Company’s auditor since 2004.")])
    assert (found["name"], found["auditor_since"]) == ("KPMG LLP", "2004")


def test_predecessor_firms_wording_and_city_between_signature_and_since():
    # Entegris, then Cadence
    a = find_auditor([_chunk("/s/ KPMG LLP We or our predecessor firms have served as the Company’s auditor since 1966.")])
    b = find_auditor([_chunk("/s/ PricewaterhouseCoopers LLP San Jose, California February 18, 2026 "
                             "We have served as the Company’s auditor since 2020.")])
    assert (a["name"], a["auditor_since"]) == ("KPMG LLP", "1966")
    assert (b["name"], b["auditor_since"]) == ("PricewaterhouseCoopers LLP", "2020")


def test_auditor_change_keeps_the_new_firm_and_lists_the_former_one():
    # Lam Research FY2026: the new firm reports on the current year, the former firm on earlier years
    found = find_auditor([
        _chunk("/s/ KPMG LLP We have served as the Company’s auditor since 2025. Santa Clara, California", cid="CH-1"),
        _chunk("in our opinion, the consolidated financial statements present fairly. /s/ Ernst & Young LLP "
               "We served as the Company’s auditor from 1981 to 2025. San Jose, California", cid="CH-2"),
        _chunk("consent of independent registered public accounting firm /s/ KPMG LLP", cid="CH-3"),
    ])
    assert found["name"] == "KPMG LLP" and found["auditor_since"] == "2025"
    assert found["former"] == ["Ernst & Young LLP"]


def test_signature_without_since_sentence_uses_the_most_frequent_signer():
    found = find_auditor([_chunk("/s/ Deloitte & Touche LLP San Jose", cid="CH-1"),
                          _chunk("/s/ Deloitte & Touche LLP", cid="CH-2")])
    assert found["name"] == "Deloitte & Touche LLP" and found["auditor_since"] is None


def test_no_firm_no_fact_and_child_chunks_are_ignored():
    assert find_auditor([_chunk("Our auditors reviewed the statements.")]) is None
    assert find_auditor([_chunk("/s/ KPMG LLP", parent=False)]) is None
