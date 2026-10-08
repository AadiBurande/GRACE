"""Board and officer rosters checked against the proxy's own count (app/graph/board_roster.py)."""

from app.graph import board_roster
from app.graph.board_roster import (
    board_without_leavers, bracketed_nicknames, choose_board, clean_text, ground_names, ground_officers, not_standing,
    resolve_names, select_director_chunks, select_officer_chunks, stated_board_size,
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


# ── Phase 6 Step 3: counts worded differently, directors who are leaving, the second look ──

def test_more_ways_a_proxy_states_its_count():
    kla = ("1. To elect the nine candidates nominated by our Board of Directors to serve as directors. "
           "Election of Nine Directors Named in this Proxy Statement. Nine incumbent directors are nominated for election.")
    assert stated_board_size(kla)["nominees"] == 9
    assert stated_board_size("The board is currently composed of 12 directors, 11 of whom are independent.")["board"] == 12
    intel = ("the Board has nominated the following 11 current directors for election. "
             "Therefore, 11 directors will stand for election at the Annual Meeting.")
    assert stated_board_size(intel)["nominees"] == 11


def test_a_page_number_is_not_a_count_of_directors():
    text = "2026 PROXY STATEMENT • PAGE 6 Director nominees Mark Blinn. 2026 PROXY STATEMENT • PAGE 6 Director nominees"
    assert stated_board_size(text)["nominees"] is None


def test_a_misspelt_name_is_not_grounded_by_the_longer_one():
    text = "Bruce E. Kiddoo has served as a director since 2020."
    assert ground_names(["Bruce Kiddo", "Bruce E. Kiddoo"], text) == ["Bruce E. Kiddoo"]


def test_directors_the_proxy_says_are_leaving():
    people = ["Omar Ishrak", "Tsu-Jae King Liu", "Risa Lavizzo-Mourey", "Lip-Bu Tan", "Frank D. Yeary"]
    text = ("We are pleased to have Lip-Bu Tan serving on the Board. Omar Ishrak, Tsu-Jae King Liu, and Risa "
            "Lavizzo-Mourey are retiring from the Board and will not stand for reelection at the Annual Meeting.")
    assert not_standing(text, people) == (["Omar Ishrak", "Tsu-Jae King Liu", "Risa Lavizzo-Mourey"], [])
    # by surname, after a heading, and named after the statement
    assert not_standing("Mr. Yeary announced his intention to retire from the Board.", people)[0] == ["Frank D. Yeary"]
    assert not_standing("RETIRING DIRECTORS Frank D. Yeary Independent Age | 63", people)[0] == ["Frank D. Yeary"]
    board = ["Roy Vallee", "Marc N. Casper", "Luis Borgen"]
    said = "Our Board did not renominate Roy Vallee and Marc N. Casper for election, and thanks Luis Borgen."
    assert not_standing(said, board)[0] == ["Roy Vallee", "Marc N. Casper"]
    # already gone is said differently, and is kept apart
    assert not_standing("(5) Mr. Vallee stepped down from the Board effective May 20, 2025.", board) == ([], ["Roy Vallee"])


def test_only_the_subject_of_the_statement_is_leaving():
    people = ["Gary Moore", "Marie Myers", "Victor Peng", "Richard Wallace", "Harry L. You"]
    table = "Gary Moore Chair ✓ Marie Myers* Chair ✓ Victor Peng ✓ Richard Wallace * Ms. Myers is not standing for reelection."
    assert not_standing(table, people)[0] == ["Marie Myers"]
    # the footnote is about someone else — someone who is not even on the list
    footnote = "Henry Samueli 1,890 Harry L. You 1,890 (2) Mr. Fernandez did not stand for re-election at the 2024 annual meeting."
    assert not_standing(footnote, people) == ([], [])
    # a policy names nobody
    assert not_standing("Outside Directors will not stand for re-election after reaching the age of 75.", people) == ([], [])
    # two spellings of one person do not hide the surname
    both = not_standing("Mr. Strachan and Mr. Switz expressed a preference to retire from the Board.",
                        ["Michael Strachan", "Robert Switz", "Robert E. Switz"])[0]
    assert both == ["Michael Strachan", "Robert E. Switz"]


def test_leaving_statements_about_several_people_and_about_one():
    people = ["Brad W. Buss", "Daniel Durn", "Michael Strachan", "Robert E. Switz", "Susie Wee", "Mark Durcan"]
    # "Messrs. A and B" names each of them
    assert not_standing("(3) Messrs. Strachan and Switz did not stand for reelection.", people)[0] == [
        "Michael Strachan", "Robert E. Switz"]
    assert not_standing("Messrs. Strachan and Switz, who resigned from the Board in June 2025, were independent.",
                        people)[1] == ["Michael Strachan", "Robert E. Switz"]
    # a remark in the singular is about the last-named person only
    one = "Our Board has determined that Messrs. Buss, Durn and Strachan (who is not standing for re-election) are experts."
    assert not_standing(one, people)[0] == ["Michael Strachan"]
    # other wordings
    assert not_standing("Dr. Wee informed our Board of Directors that she decided not to stand for re-election.",
                        people)[0] == ["Susie Wee"]
    assert not_standing("Mr. Mark Durcan, currently a member of the Board, is not being nominated for re-election.",
                        people)[0] == ["Mark Durcan"]


def test_a_retiring_director_named_more_often_than_a_nominee_cannot_complete_the_board():
    eight = NINE[:8]
    # ten people are named twice or more; the proxy states nine: which nine cannot be told from the counts
    answers = [eight + ["Jason Conley"], eight + ["Jason Conley"], eight + ["Jason Conley"], [NINE[8]], [NINE[8]]]
    assert choose_board(answers, expected=9)[1] is False
    # the proxy says who is leaving: nine remain
    board, complete, aside = board_without_leavers(answers, 9, going=["Jason Conley"], left=[])
    assert complete is True and sorted(board) == sorted(NINE) and aside == ["Jason Conley"]


def test_someone_who_left_and_came_back_stays_when_the_count_needs_them():
    answers = [NINE, NINE[:8], NINE[1:]]
    board, complete, aside = board_without_leavers(answers, 9, going=[], left=["Christine King"])
    assert complete is True and "Christine King" in board and aside == []
    # a former director in the pay table is set aside, and the count then matches
    answers = [NINE + ["Karlton D. Johnson"], NINE + ["Karlton D. Johnson"], NINE[:8]]
    board, complete, aside = board_without_leavers(answers, 9, going=[], left=["Karlton D. Johnson"])
    assert complete is True and "Karlton D. Johnson" not in board and aside == ["Karlton D. Johnson"]
    # with no count to match, those not standing again still get no seat
    board, complete, aside = board_without_leavers([NINE, NINE], None, going=["Maryann Turcke"], left=[])
    assert complete is False and "Maryann Turcke" not in board and aside == ["Maryann Turcke"]


def test_nickname_in_brackets_is_the_same_person():
    assert bracketed_nicknames("Kornelis (Neil) Smit 22,231 Jeremy (Zico) Kolter 1,055")[("neil", "smit")] == "Kornelis"


class _Scripted:
    """Answers each passage with the directors scripted for a marker found in it."""

    def __init__(self, by_marker):
        self.by_marker, self.asked = by_marker, []

    async def generate_structured(self, prompt, output_model, **kwargs):
        for marker, names in self.by_marker.items():
            if marker in prompt:
                self.asked.append(marker)
                return output_model(directors=names)
        return output_model(directors=[])


async def test_a_director_named_once_gets_a_second_look(tmp_path):
    import json

    eight, ninth = NINE[:8], NINE[8]
    roster = ("Election of directors. Our nine director nominees: nominees: director since 2019. We ask you to elect "
              "the nine nominees named here. [ROSTER] " + ", ".join(eight))
    chunks = [
        {"chunk_id": "c1", "is_parent": True, "text": roster},
        {"chunk_id": "c2", "is_parent": True, "text": roster.replace("[ROSTER]", "[SECOND]")},
        {"chunk_id": "c3", "is_parent": True,
         "text": f"Election of directors: nominees: director since 2024. [BIO] {ninth} joined in 2024. " + eight[0]},
        # a page the first round does not ask about (no roster wording), which names the ninth director again
        {"chunk_id": "c4", "is_parent": True, "text": f"[PAY] Fees earned: {ninth} 100,000; {eight[1]} 100,000."},
    ]
    (tmp_path / "chunks.json").write_text(json.dumps(chunks), encoding="utf-8")
    llm = _Scripted({"[ROSTER]": eight, "[SECOND]": eight, "[BIO]": [ninth, eight[0]], "[PAY]": [ninth, eight[1]]})
    out = await board_roster.extract_rosters(tmp_path, "Skyworks Solutions", "DEF-14A", llm=llm)
    assert "[PAY]" in llm.asked                                   # the second look
    assert out["directors_complete"] is True and sorted(out["directors"]) == sorted(NINE)

    # without that page the ninth director is named once: the board of nine is not established
    (tmp_path / "chunks.json").write_text(json.dumps(chunks[:3]), encoding="utf-8")
    (tmp_path / board_roster.CACHE_FILENAME).unlink()
    out = await board_roster.extract_rosters(tmp_path, "Skyworks Solutions", "DEF-14A", llm=llm)
    assert out["directors_complete"] is False


# ── officer tables: more layouts, tables that run on, and what makes one complete ──

def test_officer_sections_under_their_own_heading():
    found = board_roster._OFFICER_ROSTER.search
    assert found("Other Key Information Information About Our Executive Officers Name Current Title Age Experience Lip-Bu Tan 66")
    assert found("2026 PROXY STATEMENT Information About Our Executive Officers (continued) His more than 40 years of")
    assert found("The following presents information about our executive officers: Scott R. Allen Corporate Vice President")
    assert found("Our executive officers (and their ages as of November 1, 2025) are as follows: Cristiano R. Amon, age 55")
    # a reference to the section from elsewhere, and its line in the table of contents, are not the section
    assert not found("is included under the caption, “Information About Our Executive Officers” in Part I, Item 1 of this report.")
    assert not found("INFORMATION ABOUT OUR EXECUTIVE OFFICERS 38 COMPENSATION DISCUSSION AND ANALYSIS 44")


def test_an_officer_table_is_followed_onto_the_passages_that_continue_it():
    filler = "The company designs and sells wireless technology products across many markets and regions. " * 3
    start = filler + ("Information about our Executive Officers Our executive officers (and their ages as of November 1, 2025) "
                      "are as follows: Cristiano R. Amon, age 55, has served as President and Chief Executive Officer. "
                      "Heather Ace, age 55, has served as Chief Human Resources Officer since March 2020.")
    carried = start[-200:]                                        # consecutive passages overlap
    more = carried + (" Akash Palkhiwala, age 49, has served as Chief Financial Officer. Alexander H. Rogers, age 68, "
                      "has served as President, Qualcomm Technology Licensing. " + filler)
    after = more[-200:] + " Available Information. Our website address is given here. " + filler
    chunks = [{"chunk_id": "after", "is_parent": True, "text": after},
              {"chunk_id": "more", "is_parent": True, "text": more},
              {"chunk_id": "start", "is_parent": True, "text": start}]
    found, basis = select_officer_chunks(chunks)
    assert basis == board_roster.OFFICER_TABLE
    assert [c["chunk_id"] for c in found] == ["start", "more"]    # not the page after the biographies end


def test_an_officer_table_without_the_finance_chief_ends_no_tenure():
    def table(officers, filing="10-K"):
        return build_snapshot({}, "DOC-KLAC-X", "KLAC", filing, "2025-09-23", use_proxy_officers=True, roster={
            "directors": None, "directors_complete": None, "stated": None, "officers": officers,
            "officers_basis": board_roster.OFFICER_TABLE})

    partial = table([{"name": "Brian Lorig", "title": "Executive Vice President, KLA Global Services"},
                     {"name": "Virendra Kirloskar", "title": "Senior Vice President and Chief Accounting Officer"}], "DEF-14A")
    assert partial.executives == ["Brian Lorig", "Virendra Kirloskar"]
    assert partial.executives_complete is False and is_authoritative(partial, "HAS_EXECUTIVE") is False
    whole = table([{"name": "Bren Higgins", "title": "Executive Vice President and Chief Financial Officer"},
                   {"name": "Brian Lorig", "title": "Executive Vice President, KLA Global Services"}])
    assert whole.executives_complete is True and is_authoritative(whole, "HAS_EXECUTIVE") is True


def test_a_name_written_with_its_short_form_is_one_officer(tmp_path):
    import asyncio
    import json

    class Officers:
        async def generate_structured(self, prompt, output_model, **kwargs):
            return output_model(officers=[{"name": "Seshasayee Varadarajan", "title": "Senior Vice President"},
                                          {"name": "Sesha Varadarajan", "title": "Senior Vice President"},
                                          {"name": "Douglas R. Bettinger", "title": "Chief Financial Officer"}])

    text = ("Executive Officers of the Company. Name Age Title Douglas R. Bettinger 58 Chief Financial Officer "
            "Seshasayee (Sesha) Varadarajan 51 Senior Vice President. Sesha Varadarajan joined in 2004.")
    (tmp_path / "chunks.json").write_text(json.dumps([{"chunk_id": "c1", "is_parent": True, "text": text}]), encoding="utf-8")
    out = asyncio.run(board_roster.extract_rosters(tmp_path, "Lam Research", "10-K", llm=Officers()))
    assert sorted(o["name"] for o in out["officers"]) == ["Douglas R. Bettinger", "Seshasayee Varadarajan"]


async def test_a_director_the_last_proxy_said_was_leaving_is_set_aside(tmp_path):
    import json

    roster = ("Election of directors. Our nine director nominees: nominees: director since 2019. We ask you to elect "
              "the nine nominees named here. [ROSTER] " + ", ".join(NINE))
    pay = "[PAY] Director compensation for the year: nominees: director since. " + ", ".join(NINE + ["Omar Ishrak"])
    chunks = [{"chunk_id": "c1", "is_parent": True, "text": roster},
              {"chunk_id": "c2", "is_parent": True, "text": roster.replace("[ROSTER]", "[SECOND]")},
              {"chunk_id": "c3", "is_parent": True, "text": pay},
              {"chunk_id": "c4", "is_parent": True, "text": pay.replace("[PAY]", "[PAY-2]")}]
    (tmp_path / "chunks.json").write_text(json.dumps(chunks), encoding="utf-8")
    llm = _Scripted({"[ROSTER]": NINE, "[SECOND]": NINE, "[PAY]": NINE + ["Omar Ishrak"], "[PAY-2]": NINE + ["Omar Ishrak"]})
    # ten people are named twice, the proxy states nine, and it does not say again that one of them left
    out = await board_roster.extract_rosters(tmp_path, "Intel Corporation", "DEF-14A", llm=llm)
    assert out["directors_complete"] is False
    out = await board_roster.extract_rosters(tmp_path, "Intel Corporation", "DEF-14A", llm=llm, known_leavers=["Omar Ishrak"])
    assert out["directors_complete"] is True and sorted(out["directors"]) == sorted(NINE)
    assert out["not_standing"] == ["Omar Ishrak"]
