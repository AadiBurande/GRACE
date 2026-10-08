"""Headquarters from a 10-K cover page (scripts/build_company_attributes.py): the layouts seen in the corpus."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "build_company_attributes", Path(__file__).resolve().parents[3] / "scripts" / "build_company_attributes.py")
attributes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(attributes)

_HEAD = "(State or other jurisdiction of incorporation or organization) (I.R.S. Employer Identification No.) "


def _hq(address_and_marker: str):
    hq = attributes.parse_hq("Delaware 85-3971597 " + _HEAD + address_and_marker)
    return (hq["city"], hq["state"], hq["zip"]) if hq else None


def test_usual_layout():
    assert _hq("2485 Augustine Drive Santa Clara , California 95054 (Address of principal executive offices)") == (
        "Santa Clara", "California", "95054")


def test_state_code_is_spelled_out():
    assert _hq("One Analog Way Wilmington , MA 01887 (Address of principal executive offices)") == (
        "Wilmington", "Massachusetts", "01887")


def test_marker_with_zip_and_telephone_wording():
    # ON Semiconductor: the telephone number stands between the ZIP and a longer marker
    assert _hq("5701 N. Pima Road Scottsdale , AZ 85250 ( 602 ) 244-6600 (Address, zip code and telephone number, "
               "including area code, of principal executive offices)") == ("Scottsdale", "Arizona", "85250")


def test_zip_flattened_before_the_city():
    # Synopsys, Skyworks: the ZIP cell of the cover table comes out before the city
    assert _hq("675 Almanor Avenue 94085 Sunnyvale , California (Address of principal executive offices) (Zip Code)") == (
        "Sunnyvale", "California", "94085")


def test_all_capitals_cover_page():
    # Teradyne
    assert _hq("600 RIVERPARK DRIVE NORTH READING , MASSACHUSETTS 01864 (Address of principal executive offices)") == (
        "North Reading", "Massachusetts", "01864")


def test_employer_number_is_not_a_zip_and_lowercase_in_is_not_indiana():
    assert _hq("offices located in 12345 places , in 2025 (Address of principal executive offices)") is None


def test_no_marker_no_headquarters():
    assert attributes.parse_hq("2485 Augustine Drive Santa Clara, California 95054") is None
