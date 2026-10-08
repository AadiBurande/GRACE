"""People who share a name across companies are one person only when a filing says so (app/graph/person_identity.py)."""

from app.graph.entity_resolution import CompanyRef
from app.graph.person_identity import (
    cross_mention, holders_from_snapshots, middle_initials, resolve_identities, surname_mention,
)

COMPANIES = {
    "INTC": CompanyRef("INTC", "Intel Corporation", ["Intel", "Intel Corporation", "INTC"]),
    "TER": CompanyRef("TER", "Teradyne", ["Teradyne", "TER"]),
    "KLAC": CompanyRef("KLAC", "KLA Corporation", ["KLA", "KLA Corporation", "KLAC"]),
    "MRVL": CompanyRef("MRVL", "Marvell Technology", ["Marvell", "Marvell Technology", "MRVL"]),
    "CDNS": CompanyRef("CDNS", "Cadence Design Systems", ["Cadence", "Cadence Design Systems", "CDNS"], ["Cadence"]),
    "LRCX": CompanyRef("LRCX", "Lam Research", ["Lam Research", "LRCX"]),
}
TEXTS = {
    "INTC": [("DOC-INTC-DEF14A-2026", "Gregory D. Smith. Mr. Smith was Chief Financial Officer of The Boeing Company until 2021.")],
    "TER": [("DOC-TER-DEF14A-2026", "Gregory S. Smith has served as our President and Chief Executive Officer since 2023.")],
    "KLAC": [("DOC-KLAC-DEF14A-2026", "Richard Wallace has been our Chief Executive Officer since 2006.")],
    "MRVL": [("DOC-MRVL-DEF14A-2026", "RICHARD P. WALLACE Director since 2021. Mr. Wallace is President and Chief Executive "
                                      "Officer of KLA Corporation, a supplier of process control solutions.")],
    "CDNS": [("DOC-CDNS-DEF14A-2026", "Jane Doe joined our Board in 2024 after a career in venture capital.")],
    "LRCX": [("DOC-LRCX-DEF14A-2026", "Jane Doe has been a director since 2019 and chairs the audit committee.")],
}


def _resolve(holders):
    return resolve_identities(holders, COMPANIES, lambda ticker: TEXTS.get(ticker, []))


def test_middle_initials():
    assert middle_initials(["Gregory S. Smith", "Greg Smith"]) == {"S"}
    assert middle_initials(["Richard Wallace"]) == set()
    assert middle_initials(["Abhijit Y. Talwalkar", "ABHIJIT Y TALWALKAR"]) == {"Y"}


def test_conflicting_middle_initials_are_two_people():
    out = _resolve({"gregory smith": {"INTC": {"Gregory D. Smith"}, "TER": {"Gregory S. Smith"}}})
    assert out["ids"][("INTC", "gregory smith")] == "PERSON-GREGORY-SMITH--INTC"
    assert out["ids"][("TER", "gregory smith")] == "PERSON-GREGORY-SMITH--TER"
    [decision] = out["decisions"]
    assert decision["same"] is False and "middle initials differ (D at INTC, S at TER)" == decision["reason"]


def test_a_biography_naming_the_other_company_links_them():
    out = _resolve({"richard wallace": {"KLAC": {"Richard Wallace", "Richard P. Wallace"}, "MRVL": {"Richard P. Wallace"}}})
    assert out["ids"][("KLAC", "richard wallace")] == out["ids"][("MRVL", "richard wallace")] == "PERSON-RICHARD-WALLACE"
    [decision] = out["decisions"]
    assert decision["same"] is True and decision["document_id"] == "DOC-MRVL-DEF14A-2026"
    assert "Chief Executive Officer of KLA Corporation" in decision["quote"]


def test_a_shared_name_with_no_such_passage_stays_two_people():
    out = _resolve({"jane doe": {"CDNS": {"Jane Doe"}, "LRCX": {"Jane Doe"}}})
    assert out["ids"][("CDNS", "jane doe")] != out["ids"][("LRCX", "jane doe")]
    assert out["decisions"][0]["reason"] == "no filing ties this person to the other company"


def test_a_name_held_at_one_company_keeps_the_plain_id():
    out = _resolve({"lisa t su": {"AMD": {"Lisa T. Su", "Lisa Su"}}})
    assert out["ids"] == {("AMD", "lisa t su"): "PERSON-LISA-T-SU"} and out["decisions"] == []


def test_cross_mention_respects_word_like_company_names_and_nicknames():
    cadence = COMPANIES["CDNS"]
    assert cross_mention(["Jane Doe"], "Jane Doe keeps a steady cadence of site visits.", cadence) is None
    assert cross_mention(["Jane Doe"], "Jane Doe also serves on the board of Cadence Design Systems.", cadence)
    kla = COMPANIES["KLAC"]
    assert cross_mention(["Richard P. Wallace"], "Rick Wallace, chief executive of KLA, joined the board.", kla)
    assert cross_mention(["Richard P. Wallace"], "Dana Wallace of KLA spoke at the meeting.", kla) is None


def test_a_neighbours_biography_is_not_read_as_this_persons():
    lam = CompanyRef("LRCX", "Lam Research", ["Lam", "Lam Research", "LRCX"], ["Lam"])
    text = ("Jane Doe Director since 2024. Ms. Doe was a partner at a venture capital firm. "
            "Anirudh Devgan Director since 2021. Dr. Devgan also serves on the board of Lam Research.")
    assert cross_mention(["Jane Doe"], text, lam, colleagues=[["Anirudh Devgan"]]) is None
    assert cross_mention(["Anirudh Devgan"], text, lam, colleagues=[["Jane Doe"]])
    # the company named before the person belongs to whoever came before
    assert cross_mention(["Jane Doe"], "Other boards: Lam Research. Jane Doe Director since 2024.", lam) is None


def test_a_sentence_by_surname_ties_an_officer_to_a_former_employer():
    amd = CompanyRef("AMD", "Advanced Micro Devices", ["AMD", "Advanced Micro Devices"])
    text = ("Philip Carter, Senior Vice President and Chief Financial Officer; Reza Kasnavi, Executive Vice President. "
            "The Committee took into account the awards that Mr. Carter would surrender by leaving his role as "
            "Chief Accounting Officer of Advanced Micro Devices, Inc.")
    colleagues = [["Reza Kasnavi"], ["Philip G. Brace"]]
    assert cross_mention(["Philip Carter"], text, amd, colleagues) is None          # the name's own passage ends at Kasnavi
    quote = surname_mention(["Philip Carter"], text, amd, colleagues)
    assert quote.startswith("Mr. Carter") and "Chief Accounting Officer of Advanced Micro Devices" in quote
    # a list of peer companies attaches nobody to them
    peers = "Mr. Carter's pay was set against a peer group: Advanced Micro Devices, Analog Devices and Qorvo."
    assert surname_mention(["Philip Carter"], peers, amd, colleagues) is None
    # another person named in between, or a colleague with the same surname, and the sentence proves nothing
    assert surname_mention(["Philip Carter"], "Mr. Carter and Mr. Brace, formerly of Advanced Micro Devices, agreed.",
                           amd, colleagues) is None
    assert surname_mention(["Philip Carter"], text, amd, colleagues + [["Dana Carter"]]) is None

    holders = {"philip carter": {"AMD": {"Philip M. Carter"}, "SWKS": {"Philip Carter"}},
               "reza kasnavi": {"SWKS": {"Reza Kasnavi"}}}
    companies = {"AMD": amd, "SWKS": CompanyRef("SWKS", "Skyworks Solutions", ["Skyworks", "SWKS"])}
    out = resolve_identities(holders, companies, lambda t: [("DOC-SWKS-DEF14A-2026", text)] if t == "SWKS" else [])
    assert out["ids"][("AMD", "philip carter")] == out["ids"][("SWKS", "philip carter")] == "PERSON-PHILIP-CARTER"
    assert out["decisions"][0]["quote"].startswith("Mr. Carter")


def test_a_name_at_three_companies_links_through_one_biography():
    companies = {**COMPANIES,
                 "ADI": CompanyRef("ADI", "Analog Devices", ["ADI", "Analog Devices"]),
                 "SNPS": CompanyRef("SNPS", "Synopsys", ["SNPS", "Synopsys"])}
    texts = {"ADI": [("DOC-ADI-DEF14A-2026", "Mercedes Johnson Director since 2015. Other public boards: Synopsys, Teradyne.")],
             "SNPS": [("DOC-SNPS-DEF14A-2026", "Mercedes Johnson has served on our Board since 2017.")],
             "TER": [("DOC-TER-DEF14A-2026", "Mercedes Johnson has been a director since 2014.")]}
    holders = {"mercedes johnson": {t: {"Mercedes Johnson"} for t in ("ADI", "SNPS", "TER")}}
    out = resolve_identities(holders, companies, lambda ticker: texts.get(ticker, []))
    assert {out["ids"][(t, "mercedes johnson")] for t in ("ADI", "SNPS", "TER")} == {"PERSON-MERCEDES-JOHNSON"}
    assert [d["same"] for d in out["decisions"]] == [True, True, True]
    assert out["decisions"][2]["reason"] == "each is linked to the same person at another company"   # SNPS–TER


def test_holders_from_snapshots():
    snaps = [{"ticker": "TER", "ceo": ["Gregory S. Smith"], "executives": ["Sanjay Mehta"], "directors": ["Gregory S. Smith"]},
             {"ticker": "INTC", "ceo": [], "executives": [], "directors": ["Gregory D. Smith"]}]
    holders = holders_from_snapshots(snaps)
    assert holders["gregory smith"] == {"TER": {"Gregory S. Smith"}, "INTC": {"Gregory D. Smith"}}
    assert holders["sanjay mehta"] == {"TER": {"Sanjay Mehta"}}
