"""
Unit tests for leadership extraction (app/graph/leadership.py).

Grounding cases come from real model output on Intel's January 2025 10-K:
invented names ("Rajesh Nair") from an exhibit list, and "Patrick Gelsinger"
tagged CEO from "Retirement and Separation Agreement … Patrick Gelsinger".
"""

import json

from app.graph.leadership import (
    build_snapshot,
    cue_score,
    extract_filing,
    ground_people,
    select_chunks,
)

EXHIBITS = (
    "10.20 Retirement and Separation Agreement between Intel Corporation and Patrick Gelsinger, "
    "dated December 1, 2024. 10.21 Intel Corporation Executive Severance Plan."
)
EXEC_OFFICERS = (
    "Information About Our Executive Officers. David Zinsner, Interim Co-Chief Executive Officer, "
    "Executive Vice President and Chief Financial Officer. Michelle Johnston Holthaus, Interim "
    "Co-Chief Executive Officer and Chief Executive Officer of Intel Products. April Miller Boise, "
    "Executive Vice President and Chief Legal Officer."
)


class TestGrounding:
    def test_names_absent_from_the_text_are_dropped(self):
        people = [{"name": "Rajesh Nair", "roles": ["executive"], "title": "EVP"}]
        assert ground_people(people, EXHIBITS) == []

    def test_retired_ceo_in_an_exhibit_is_not_a_ceo(self):
        people = [{"name": "Patrick Gelsinger", "roles": ["ceo"], "title": ""}]
        assert ground_people(people, EXHIBITS) == []

    def test_roles_need_supporting_words_near_the_name(self):
        text = "Frank Yeary chairs the audit committee meetings."
        people = [{"name": "Frank Yeary", "roles": ["ceo", "chair"], "title": ""}]
        assert ground_people(people, text) == [{"name": "Frank Yeary", "roles": ["chair"], "title": ""}]

    def test_invented_role_names_are_ignored_not_fatal(self):
        people = [{"name": "April Miller Boise", "roles": ["corporate_secretary", "executive"], "title": ""}]
        assert ground_people(people, EXEC_OFFICERS)[0]["roles"] == ["executive"]

    def test_interim_co_ceo_title_becomes_the_interim_role_when_the_text_says_so(self):
        people = [{"name": "Michelle Johnston Holthaus", "roles": ["executive"],
                   "title": "Interim Co-Chief Executive Officer"}]
        assert "interim_ceo" in ground_people(people, EXEC_OFFICERS)[0]["roles"]
        # The same title claimed for someone the text never calls interim CEO is not upgraded
        text = "April Miller Boise, Executive Vice President and Chief Legal Officer."
        people = [{"name": "April Miller Boise", "roles": ["executive"], "title": "Interim Co-Chief Executive Officer"}]
        assert ground_people(people, text)[0]["roles"] == ["executive"]

    def test_duplicates_collapse_to_one_person(self):
        people = [
            {"name": "David Zinsner", "roles": ["executive"], "title": ""},
            {"name": "David A. Zinsner", "roles": ["executive"], "title": ""},
        ]
        assert len(ground_people(people, EXEC_OFFICERS + " David A. Zinsner")) == 1


class TestSnapshot:
    def test_interim_co_ceos_from_titles(self):
        chunk_people = {
            "c1": [
                {"name": "David Zinsner", "roles": ["interim_ceo", "executive"],
                 "title": "Interim Co-Chief Executive Officer and Chief Financial Officer"},
                # grounding has already turned her "Interim Co-CEO" title into the interim role
                {"name": "Michelle Johnston Holthaus", "roles": ["interim_ceo", "executive"],
                 "title": "Interim Co-Chief Executive Officer"},
                {"name": "April Miller Boise", "roles": ["executive"], "title": "Chief Legal Officer"},
            ]
        }
        snap = build_snapshot(chunk_people, "DOC-INTC-10-K-2025", "INTC", "10-K", "2025-01-31")
        assert snap.ceo == ["David Zinsner", "Michelle Johnston Holthaus"]
        assert snap.interim_ceo
        assert snap.executives == ["April Miller Boise"]
        assert snap.directors == []            # a 10-K is not a board source

    def test_the_most_named_ceo_wins_over_a_stray_mention(self):
        chunk_people = {
            "a": [{"name": "Lip-Bu Tan", "roles": ["ceo"], "title": "Chief Executive Officer"}],
            "b": [{"name": "Lip-Bu Tan", "roles": ["ceo", "director"], "title": ""}],
            "c": [{"name": "Michelle Johnston Holthaus", "roles": ["ceo"], "title": ""}],
        }
        snap = build_snapshot(chunk_people, "DOC-INTC-DEF14A-2025", "INTC", "DEF-14A", "2025-03-27")
        assert snap.ceo == ["Lip-Bu Tan"] and not snap.interim_ceo
        assert snap.directors == ["Lip-Bu Tan"]
        assert snap.executives == []            # proxies are not an executive source

    def test_surname_only_mentions_resolve_or_drop(self):
        chunk_people = {
            "a": [{"name": "Jen-Hsun Huang", "roles": ["ceo"], "title": ""}],
            "b": [{"name": "Mr. Huang", "roles": ["director"], "title": ""},
                  {"name": "Ms. Burgess", "roles": ["director"], "title": ""}],
        }
        snap = build_snapshot(chunk_people, "DOC-NVDA-DEF14A-2026", "NVDA", "DEF-14A", "2026-05-12")
        assert snap.directors == ["Jen-Hsun Huang"]

    def test_a_directors_outside_ceo_job_is_not_a_ceo_role(self):
        # Real case: Applied Materials 2026 proxy, director bio "Chief Executive Officer, Coherent Corp."
        chunk_people = {
            "a": [{"name": "Gary E. Dickerson", "roles": ["ceo"], "title": "President and Chief Executive Officer"}],
            "b": [{"name": "James R. Anderson", "roles": ["ceo", "director"], "title": "Chief Executive Officer, Coherent Corp."}],
            "c": [{"name": "James R. Anderson", "roles": ["ceo"], "title": "Chief Executive Officer of Coherent"}],
            "d": [{"name": "Gary E. Dickerson", "roles": ["ceo", "director"], "title": ""}],
        }
        snap = build_snapshot(
            chunk_people, "DOC-AMAT-DEF14A-2026", "AMAT", "DEF-14A", "2026-01-28",
            company_aliases=["Applied Materials, Inc.", "Applied Materials", "AMAT"],
        )
        assert snap.ceo == ["Gary E. Dickerson"]
        assert "James R. Anderson" in snap.directors

    def test_further_titles_after_ceo_are_not_another_company(self):
        # Real case: Intel 10-K 2025 — must stay an interim CEO, not be read as an outside job
        chunk_people = {
            "a": [{"name": "David Zinsner", "roles": ["interim_ceo", "executive"],
                   "title": "Interim Co-Chief Executive Officer, Executive Vice President and Chief Financial Officer"}],
            "b": [{"name": "Michelle Johnston Holthaus", "roles": ["interim_ceo"],
                   "title": "Interim Co-Chief Executive Officer and Chief Executive Officer of Intel Products"}],
        }
        snap = build_snapshot(chunk_people, "D", "INTC", "10-K", "2025-01-31", company_aliases=["Intel", "INTC"])
        assert snap.ceo == ["David Zinsner", "Michelle Johnston Holthaus"]

    def test_division_ceo_title_stays_with_the_filer(self):
        chunk_people = {"a": [{"name": "Lip-Bu Tan", "roles": ["ceo"], "title": "Chief Executive Officer of Intel"}]}
        snap = build_snapshot(chunk_people, "D", "INTC", "10-K", "2026-01-23", company_aliases=["Intel", "INTC"])
        assert snap.ceo == ["Lip-Bu Tan"]

    def test_former_titles_are_ignored(self):
        chunk_people = {"a": [{"name": "Pat Gelsinger", "roles": ["ceo"], "title": "Former Chief Executive Officer"}]}
        snap = build_snapshot(chunk_people, "D", "INTC", "10-K", "2025-01-31")
        assert snap.ceo == []


class TestChunkSelection:
    def test_leadership_chunks_are_ranked_and_capped(self):
        filler = "The company designs products for data center customers. " * 20
        chunks = [
            {"chunk_id": f"p{i}", "is_parent": True, "text": filler + ("Chief Executive Officer " * i)}
            for i in range(12)
        ] + [{"chunk_id": "child", "is_parent": False, "text": filler + "Chief Executive Officer " * 50}]
        picked = select_chunks(chunks, "10-K")
        assert [c["chunk_id"] for c in picked] == ["p11", "p10", "p9", "p8", "p7", "p6"]
        assert cue_score("Director since 2019. Chair of the Board.") == 2


class FakeLLM:
    def __init__(self):
        self.calls = 0

    async def generate_structured(self, prompt, output_model, **kwargs):
        self.calls += 1
        return output_model.model_validate(
            {"people": [{"name": "David Zinsner", "roles": ["interim_ceo"], "title": "Interim Co-Chief Executive Officer"}]}
        )


async def test_extraction_resumes_from_the_cache(tmp_path):
    filler = "Intel designs and manufactures semiconductor products for many markets. " * 10
    (tmp_path / "chunks.json").write_text(json.dumps([
        {"chunk_id": "c1", "is_parent": True, "text": filler + EXEC_OFFICERS},
    ]))
    llm = FakeLLM()
    first = await extract_filing(tmp_path, "Intel Corporation", "10-K", llm=llm)
    second = await extract_filing(tmp_path, "Intel Corporation", "10-K", llm=llm)
    assert llm.calls == 1                       # second run served from leadership_cache.json
    assert first == second and first["c1"][0]["name"] == "David Zinsner"


def test_a_name_in_the_exhibit_index_holds_no_role():
    index = ("*10.65 Offer Letter, dated October 9, 2024 by and between Advanced Micro Devices, Inc. and Philip Carter, "
             "filed as Exhibit 10.1 to AMD’s Current Report on Form 8-K dated November 18, 2024, is hereby incorporated "
             "by reference. *10.66 Advanced Micro Devices, Inc. Executive Severance Plan for Executive and Senior Vice Presidents.")
    people = [{"name": "Philip Carter", "roles": ["executive"], "title": "Chief Accounting Officer"}]
    assert ground_people(people, index) == []
    # the same name on the signature page is a role
    signed = "/s/ Philip M. Carter Corporate Vice President, Chief Accounting Officer (Principal Accounting Officer) February 5, 2025"
    assert [p["name"] for p in ground_people([{**people[0], "name": "Philip M. Carter"}], index + " " + signed)] == ["Philip M. Carter"]
