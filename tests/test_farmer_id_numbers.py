"""Which numbers are Gen1's: pure, no database."""
from farmer_profile import farmer_ids as F


def person(odoo_id, farmer_id=None, unique_id=None, archived=False, is_farmer="yes"):
    return {"odoo_id": odoo_id, "farmer_id": farmer_id, "unique_id": unique_id, "archived": archived,
            "is_farmer": is_farmer}


def test_a_farmer_id_is_fr_and_ten_digits():
    assert F.number_of("FR-0123456789") == "0123456789"
    for wrong in ("FR-123", "FR-012345678901", "0123456789", "FR 0123456789", "fr-0123456789", "", None):
        assert F.number_of(wrong) is None, wrong


def test_a_number_however_it_is_written():
    for written in ("FR-0123456789", "fr-0123456789", "FR 0123456789", "0123456789", " FR-0123456789\t"):
        assert F.digits_of(written) == "0123456789", written
    for other in ("FR-12345678", "FR-012345678901", "FR-01234x6789", "XX-0123456789", "", None):
        assert F.digits_of(other) is None, other


def test_carried_over_as_it_is_without_spaces_around_it():
    assert F.clean(" FR-12345678\t") == "FR-12345678"
    assert F.clean("fr-0123456789") == "fr-0123456789"
    assert F.clean("  ") is None and F.clean(None) is None


def test_a_number_written_otherwise_is_reserved():
    got = F.numbers([person(1, "fr-1000000001"), person(2, "1000000002"), person(3, "FR-12345678")])
    assert got == {"1000000001": {1}, "1000000002": {2}}


def test_every_persons_number_is_reserved():
    """A person who is not a farmer, or is archived, has a number too: Gen1 shows the Farmer ID only for farmers."""
    got = F.numbers([person(1, "FR-1000000001", "1000000001"),
                     person(2, None, "1000000002", is_farmer="no"),
                     person(3, None, "1000000003", archived=True),
                     person(4, "FR-1000000004", None)])
    assert got == {"1000000001": {1}, "1000000002": {2}, "1000000003": {3}, "1000000004": {4}}


def test_a_number_two_people_have_is_theirs_both():
    got = F.numbers([person(1, "FR-1000000001", "1000000001"), person(2, None, "1000000001")])
    assert got == {"1000000001": {1, 2}}


def test_a_farmer_id_and_unique_id_that_differ_are_both_reserved():
    assert F.numbers([person(1, "FR-1000000001", "1000000009")]) == {"1000000001": {1}, "1000000009": {1}}


def test_what_is_no_number_is_not_reserved():
    assert F.numbers([person(1, "FR-12", "12"), person(2, "FR-ABCDEFGHIJ", "1000000x02")]) == {}


def test_not_configured_without_the_setting(monkeypatch):
    monkeypatch.setenv(F.SETTING, " ")
    assert not F.configured()
    try:
        F.pool_connection()
        raise AssertionError("it should refuse")
    except F.PoolUnavailable as exc:
        assert F.SETTING in str(exc)
