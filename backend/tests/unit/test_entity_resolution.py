"""Unit tests for person / company resolution (app/graph/entity_resolution.py)."""

import json

from app.graph.entity_resolution import (
    clean_person_name,
    is_full_name,
    load_companies,
    person_id,
    person_key,
    resolve_surnames,
)


class TestPersonNames:
    def test_honorifics_suffixes_and_nicknames_in_parentheses_are_removed(self):
        assert clean_person_name("Dr. Tsu-Jae King Liu") == "Tsu-Jae King Liu"
        assert clean_person_name("Jen-Hsun (Jensen) Huang") == "Jen-Hsun Huang"
        assert clean_person_name("Mr. John Smith Jr.") == "John Smith"

    def test_all_caps_names_are_title_cased(self):
        assert clean_person_name("A. BROOKE SEAWELL") == "A. Brooke Seawell"
        assert clean_person_name("DAWN HUDSON") == "Dawn Hudson"
        assert person_key("DAWN HUDSON") == person_key("Dawn Hudson")

    def test_middle_initials_do_not_split_a_person(self):
        assert person_key("David A. Zinsner") == person_key("David Zinsner")
        assert person_key("Stacy J. Smith") == person_key("Stacy Smith")

    def test_nicknames_and_aliases_resolve_to_one_person(self):
        assert person_key("Pat Gelsinger") == person_key("Patrick Gelsinger")
        assert person_key("Jensen Huang") == person_key("Jen-Hsun Huang")

    def test_different_people_stay_different(self):
        assert person_key("Lip-Bu Tan") != person_key("Lisa Su")

    def test_person_id_is_stable_and_readable(self):
        assert person_id("Mr. Lip-Bu Tan") == person_id("Lip-Bu Tan") == "PERSON-LIP-BU-TAN"

    def test_surname_only_names_are_not_full_names(self):
        assert not is_full_name("Mr. Huang")
        assert is_full_name("Jen-Hsun Huang")

    def test_bodies_are_not_people(self):
        assert not is_full_name("Board of Directors")
        assert not is_full_name("Audit Committee")

    def test_stray_leading_letter_is_dropped_but_initials_kept(self):
        assert clean_person_name("M Timothy M. Archer") == "Timothy M. Archer"
        assert clean_person_name("A. Brooke Seawell") == "A. Brooke Seawell"


class TestSurnameResolution:
    def test_unique_surname_resolves_to_the_full_name(self):
        out = resolve_surnames(["Jen-Hsun Huang", "Mr. Huang", "Tench Coxe"])
        assert out["Mr. Huang"] == "Jen-Hsun Huang"

    def test_ambiguous_or_unknown_surname_is_dropped(self):
        out = resolve_surnames(["Stacy Smith", "Brad Smith", "Mr. Smith", "Ms. Burgess"])
        assert out["Mr. Smith"] is None
        assert out["Ms. Burgess"] is None


def test_canonical_companies_from_manifest(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps([
        {"ticker": "NVDA", "company": "NVIDIA Corporation", "document_id": "DOC-NVDA-10-K-2026"},
        {"ticker": "NVDA", "company": "NVIDIA Corporation", "document_id": "DOC-NVDA-DEF14A-2026"},
        {"ticker": "INTC", "company": "Intel Corporation", "document_id": "DOC-INTC-10-K-2026"},
    ]))
    companies = load_companies(manifest)
    assert set(companies) == {"NVDA", "INTC"}
    assert companies["INTC"].id == "COMPANY-INTC"
    assert "Intel" in companies["INTC"].aliases and "INTC" in companies["INTC"].aliases


def test_nickname_degree_and_short_form_variants():
    from app.graph.entity_resolution import clean_person_name, person_key, resolve_surnames
    assert person_key("Abhi Y. Talwalkar") == person_key("Abhijit Y. Talwalkar")
    assert clean_person_name("Henry Samueli Ph.D.") == "Henry Samueli"
    resolved = resolve_surnames(["Kian Low", "Check Kian Low", "Hock E. Tan"])
    assert resolved["Kian Low"] == "Check Kian Low" and resolved["Hock E. Tan"] == "Hock E. Tan"
    # two different people sharing a surname stay apart
    resolved = resolve_surnames(["Mark Smith", "Anne Smith"])
    assert resolved["Mark Smith"] == "Mark Smith" and resolved["Anne Smith"] == "Anne Smith"


def test_short_names_a_company_goes_by(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps([
        {"ticker": "CDNS", "company": "Cadence Design Systems"}, {"ticker": "ON", "company": "ON Semiconductor"},
    ]), encoding="utf-8")
    companies = load_companies(manifest)
    assert "Cadence" not in companies["CDNS"].aliases                 # not derivable from the registered name
    (tmp_path / "company_aliases.json").write_text(json.dumps({
        "CDNS": {"aliases": ["Cadence"], "exact_case": ["Cadence"]}, "ON": {"aliases": ["onsemi"]},
    }), encoding="utf-8")
    companies = load_companies(manifest)
    assert "Cadence" in companies["CDNS"].aliases and "onsemi" in companies["ON"].aliases
    # a name that is also a word is matched as written; a ticker too; other names in any case
    assert companies["CDNS"].match_flags("Cadence") == 0 and companies["CDNS"].match_flags("CDNS") == 0
    assert companies["CDNS"].match_flags("Cadence Design Systems") != 0 and companies["ON"].match_flags("onsemi") != 0
