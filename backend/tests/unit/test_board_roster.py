"""Board and officer rosters checked against the proxy's own count (app/graph/board_roster.py)."""

from app.graph import board_roster
from app.graph.board_roster import (
    choose_board, clean_text, ground_names, ground_officers, resolve_names, select_director_chunks,
    select_officer_chunks, stated_board_size,
)
from app.graph.leadership import FilingSnapshot, build_snapshot
from app.graph.temporal import edge_history, is_authoritative, replay

NINE = ["Christine King", "Philip G. Brace", "Alan S. Batey", "Kevin L. Beebe", "Eric J. Guerin",
        "Suzanne E. McBride", "David P. McGlade", "Robert A. Schriesheim", "Maryann Turcke"]


# ── what the proxy says about its own board ──────────────────────────────────

def test_nominee_count_from_repeated_statements():
    text = ("To elect the following nine individuals nominated to serve as directors. " * 2
            + "The Board has determined that eight of the nine members of the Board are independent.")
    stated = stated_board_size(text)
    assert (stated["nominees"], stated["board"], stated["expected"]) == (9, 9, 9)
    assert stated["classified"] is False


def test_nominees_are_expected_even_when_the_board_is_larger():
    # a director retiring at the meeting: ten nominees, eleven sitting directors
    text = "our ten director nominees. " * 3 + "Our Board currently consists of eleven directors."
    assert stated_board_size(text)["expected"] == 10


def test_classified_board_expects_the_whole_board_not_one_class():
    text = ("to elect three directors. to elect three directors. Class I directors serve until 2027. "
            "Class II directors serve until 2028. Class III directors are the nominees. "
            "The Board of Directors currently consists of nine members.")
    stated = stated_board_size(text)
    assert stated["classified"] is True and stated["expected"] == 9


def test_no_clear_statement_gives_no_expectation():
    assert stated_board_size("The Board met six times. We elect auditors annually.")["expected"] is None
    # a single stray mention is not enough for the nominee count, and two rival numbers cancel out
    assert stated_board_size("our four nominees for the audit award and our six director nominees")["nominees"] is None


# ── grounding and choosing the board ─────────────────────────────────────────

def test_names_must_be_full_and_present_in_the_passage():
    text = "Nominees: Christine King, Alan S. Batey and Dr. Azita Saleki-Gerhardt."
    assert ground_names(["Christine King", "Mr. Batey", "Dr. Azita Saleki-Gerhardt", "Invented Person", "Christine King"],
                        text) == ["Christine King", "Azita Saleki-Gerhardt"]


def test_officers_need_a_title_and_are_not_former():
    text = "Thad Trent 58 Executive Vice President and Chief Financial Officer. Jane Roe, former Chief Legal Officer. Sam Poe."
    officers = ground_officers([{"name": "Thad Trent", "title": "Executive Vice President and Chief Financial Officer"},
                                {"name": "Jane Roe", "title": "Former Chief Legal Officer"},
                                {"name": "Sam Poe", "title": ""}], text)
    assert officers == [{"name": "Thad Trent", "title": "Executive Vice President and Chief Financial Officer"}]


def test_board_is_complete_when_a_passage_gives_the_stated_number():
    ownership_table = NINE + ["Kris Sennesael", "Carlos S. Bori", "Reza Kasnavi"]      # directors and officers mixed
    board, complete = choose_board([ownership_table, NINE, NINE[:8], NINE], expected=9)
    assert complete is True and sorted(board) == sorted(NINE)


def test_surname_only_passage_counts_for_the_full_names_found_elsewhere():
    resolved = {"Adams": "Mark W. Adams", "Van den hove": "Luc Van den hove", "Smith": None}
    text = "The Board determined that Messrs. Adams, Smith and Dr. Van den hove are independent."
    assert ground_names(["Adams", "Smith", "Van den hove", "Chew"], text, resolved) == ["Mark W. Adams", "Luc Van den hove"]
    assert ground_names(["Adams"], "No such surname here.", resolved) == []
    # the map itself: a one-word and a several-word surname resolve to the one full name ending with them
    found = resolve_names(["Mark W. Adams", "Adams", "Luc Van den hove", "Van den hove", "Lewis Chew"])
    assert found["Adams"] == "Mark W. Adams" and found["Van den hove"] == "Luc Van den hove"
    assert found["Lewis Chew"] == "Lewis Chew"


def test_board_is_complete_when_exactly_the_stated_number_stand_out():
    # no single passage has all nine, but nine people are named by several passages and nobody else is
    board, complete = choose_board([NINE[:8], NINE[1:], NINE[:5] + ["Kris Sennesael"], NINE[4:]], expected=9)
    assert complete is True and sorted(board) == sorted(NINE)
    # an officer named as often as the last director: the ninth place is not clear
    tie = [NINE[:8] + ["Kris Sennesael"], NINE[:8] + ["Kris Sennesael"], NINE[8:], NINE[8:]]
    assert choose_board(tie, expected=9)[1] is False


def test_board_is_incomplete_without_a_matching_passage():
    board, complete = choose_board([NINE[:5], NINE[:5], NINE[2:6], ["Kris Sennesael"] + NINE[:3]], expected=9)
    assert complete is False
    assert "Kris Sennesael" not in board              # named once: not enough to add a seat
    assert set(NINE[2:5]) <= set(board)


def test_no_stated_count_never_gives_a_complete_board():
    assert choose_board([NINE, NINE], expected=None)[1] is False


def test_roster_passages_are_ranked_and_officer_tables_found():
    chunks = [
        {"chunk_id": "A", "is_parent": True, "text": "Risk factors about supply. The market is competitive."},
        {"chunk_id": "B", "is_parent": True, "text": "Election of Directors. Nominees: 1a. Christine King. Director since 2014. Independent. "
                                                      "Nominee Alan S. Batey, director since 2019, independent, Compensation Committee."},
        {"chunk_id": "C", "is_parent": True, "text": "Information about our Executive Officers. Certain information concerning our executive "
                                                      "officers as of February 9, 2026 is set forth below. Name Age Position Thad Trent 58 CFO"},
        {"chunk_id": "D", "is_parent": True, "text": "The base salaries for our named executive officers are set forth below: Name Age Salary"},
        {"chunk_id": "E", "is_parent": False, "text": "Nominees: director since director since nominees nominees"},
    ]
    assert [c["chunk_id"] for c in select_director_chunks(chunks)] == ["B"]
    found, basis = select_officer_chunks(chunks)
    assert [c["chunk_id"] for c in found] == ["C"] and basis == board_roster.OFFICER_TABLE   # not the compensation table


def test_named_executive_officer_list_is_a_last_resort_for_proxies_only():
    neo = {"chunk_id": "N", "is_parent": True,
           "text": "Throughout this proxy statement, we refer to the “Named Executive Officers” listed below. "
                   "Name Title John T.C. Lee President and Chief Executive Officer"}
    assert select_officer_chunks([neo]) == ([], None)
    found, basis = select_officer_chunks([neo], allow_neo_list=True)
    assert [c["chunk_id"] for c in found] == ["N"] and basis == board_roster.NEO_LIST
    table = {"chunk_id": "T", "is_parent": True,
             "text": "Qorvo’s current executive officers are as follows: Name Age Title Robert A. Bruggeworth 64 President"}
    found, basis = select_officer_chunks([neo, table], allow_neo_list=True)
    assert [c["chunk_id"] for c in found] == ["T"] and basis == board_roster.OFFICER_TABLE     # the table wins


def test_clean_text_drops_zero_width_padding():
    assert clean_text("Alan​ ​ ​ S. Batey") == "Alan S. Batey"


# ── snapshot and replay ───────────────────────────────────────────────────────

def _proxy(doc, date, roster):
    return build_snapshot({}, doc, "SWKS", "DEF-14A", date, roster=roster)


def test_snapshot_takes_the_roster_board_and_records_the_check():
    snap = _proxy("DOC-SWKS-DEF14A-2025", "2025-03-28",
                  {"directors": NINE, "directors_complete": True, "stated": {"expected": 9}, "officers": []})
    assert snap.directors == sorted(NINE) and snap.directors_complete is True and snap.stated_directors == 9


def test_only_a_complete_board_ends_a_tenure():
    full_2025 = _proxy("DOC-SWKS-DEF14A-2025", "2025-03-28",
                       {"directors": NINE, "directors_complete": True, "stated": {"expected": 9}, "officers": []})
    thin_2026 = _proxy("DOC-SWKS-DEF14A-2026", "2026-04-03",       # six names found where the proxy states nine
                       {"directors": NINE[:6], "directors_complete": False, "stated": {"expected": 9}, "officers": []})
    assert is_authoritative(thin_2026, "BOARD_MEMBER") is False
    history = edge_history(replay([full_2025, thin_2026]), "SWKS", "BOARD_MEMBER")
    assert all(end is None for _, _, end in history) and len(history) == 9

    full_2026 = _proxy("DOC-SWKS-DEF14A-2026", "2026-04-03",
                       {"directors": NINE[:8], "directors_complete": True, "stated": {"expected": 8}, "officers": []})
    history = {name: end for name, _, end in edge_history(replay([full_2025, full_2026]), "SWKS", "BOARD_MEMBER")}
    assert history["Maryann Turcke"] == "2026-04-03" and history["Christine King"] is None


def test_snapshots_from_before_the_check_keep_the_old_rule():
    old = FilingSnapshot("DOC-X-DEF14A-2025", "X", "DEF-14A", "2025-03-01", directors=NINE[:5])
    assert old.directors_complete is None and is_authoritative(old, "BOARD_MEMBER") is True
    assert is_authoritative(FilingSnapshot("DOC-X-DEF14A-2026", "X", "DEF-14A", "2026-03-01", directors=NINE[:4]),
                            "BOARD_MEMBER") is False


def test_officer_table_replaces_general_executives_in_a_10k_but_a_proxy_needs_the_flag():
    officers = [{"name": "Thad Trent", "title": "Executive Vice President and Chief Financial Officer"},
                {"name": "Simon Keeton", "title": "Group President, PSG"}]
    roster = {"directors": None, "directors_complete": None, "stated": None, "officers": officers,
              "officers_basis": board_roster.OFFICER_TABLE}
    annual = build_snapshot({}, "DOC-ON-10-K-2026", "ON", "10-K", "2026-02-09", roster=roster)
    assert annual.executives == ["Simon Keeton", "Thad Trent"] and annual.executives_from_proxy is False
    assert annual.executives_complete is True and is_authoritative(annual, "HAS_EXECUTIVE") is True
    # a 10-K without the table names officers only in passing: it adds them but ends no tenure
    no_table = build_snapshot({"c": [{"name": "Thad Trent", "roles": {"executive"}, "title": "Chief Financial Officer"},
                                     {"name": "Simon Keeton", "roles": {"executive"}, "title": "Group President"}]},
                              "DOC-QRVO-10-K-2026", "QRVO", "10-K", "2026-05-08",
                              roster={"directors": None, "directors_complete": None, "stated": None, "officers": []})
    assert no_table.executives_complete is False and is_authoritative(no_table, "HAS_EXECUTIVE") is False
    assert annual.titles["Thad Trent"] == "Executive Vice President and Chief Financial Officer"

    proxy_roster = {"directors": NINE, "directors_complete": True, "stated": {"expected": 9}, "officers": officers,
                    "officers_basis": board_roster.NEO_LIST}
    assert _proxy("DOC-SWKS-DEF14A-2026", "2026-04-03", proxy_roster).executives == []
    flagged = build_snapshot({}, "DOC-TER-DEF14A-2026", "TER", "DEF-14A", "2026-03-27", roster=proxy_roster,
                             use_proxy_officers=True)
    assert flagged.executives == ["Simon Keeton", "Thad Trent"] and flagged.executives_from_proxy is True
    assert is_authoritative(flagged, "HAS_EXECUTIVE") is False       # a named-executive-officers list ends no tenure
    table = build_snapshot({}, "DOC-TER-DEF14A-2026", "TER", "DEF-14A", "2026-03-27", use_proxy_officers=True,
                           roster={**proxy_roster, "officers_basis": board_roster.OFFICER_TABLE})
    assert table.executives_complete is True and is_authoritative(table, "HAS_EXECUTIVE") is True


def test_module_prompts_ask_only_for_the_roster():
    assert '"directors"' in board_roster.directors_prompt("Skyworks Solutions", "Nominees: Christine King")
    assert '"officers"' in board_roster.officers_prompt("ON Semiconductor", "Name Age Position")
