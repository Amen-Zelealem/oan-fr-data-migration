"""Reading Gen1's change log values: the forms psycopg2 and Python leave in its text columns."""
from datetime import date, datetime

import pytest

from farmer_profile import gen1_log as G


@pytest.mark.parametrize("text, kind, value", [
    ("(12,Amhara)", G.M2O, 12), ("(12, 'Amhara')", G.M2O, 12), ('(3,"Addis Ababa")', G.M2O, 3), ("7", G.M2O, 7),
    ("false", G.M2O, None), ("False", G.M2O, None), (None, G.M2O, None),
    ("{3,4}", G.M2M, [3, 4]), ("[3, 4]", G.M2M, [3, 4]), ("{}", G.M2M, []), ("false", G.M2M, []),
    ("true", G.BOOL, True), ("False", G.BOOL, False), ("f", G.BOOL, False), ("", G.BOOL, None),
    ("2024-05-01", G.DATE, date(2024, 5, 1)), ("false", G.DATE, None),
    ("2024-05-01 10:02:03", G.DATETIME, datetime(2024, 5, 1, 10, 2, 3)),
    ("2024-05-01T10:02:03", G.DATETIME, datetime(2024, 5, 1, 10, 2, 3)),
    ("1.5", G.FLOAT, 1.5), ("3", G.INT, 3), ("3.0", G.INT, 3),
    ("Abebe", G.STR, "Abebe"), ("false", G.STR, None), (" yes", G.STR, " yes"),
])
def test_parse(text, kind, value):
    assert G.parse(text, kind) == value


@pytest.mark.parametrize("text, kind", [("[(6, 0, [1, 2])]", G.M2M), ("Amhara", G.M2O), ("maybe", G.BOOL),
                                        ("not a date", G.DATE)])
def test_unparsed(text, kind):
    with pytest.raises(G.Unparsed):
        G.parse(text, kind)


def test_group_key():
    at = datetime(2026, 3, 5, 22, 1, 10)
    assert G.group_key({"http_request_id": 9, "gen1_user_id": 2, "changed_at": at}) == ("request", 9)
    a = G.group_key({"http_request_id": None, "gen1_user_id": 2, "changed_at": at})
    b = G.group_key({"http_request_id": None, "gen1_user_id": 2, "changed_at": at.replace(second=59)})
    c = G.group_key({"http_request_id": None, "gen1_user_id": 3, "changed_at": at})
    assert a == b != c


def test_source_of_users():
    assert G.source_of({"id": 40, "login": "agent", "share": True}) == "AGENT_PORTAL"
    assert G.source_of({"id": 2, "login": "admin", "share": False}) == "PARTNER"
    assert G.source_of({"id": 40, "login": "staff", "share": False}) == "STAFF_PORTAL"
    assert G.source_of(None) == "PARTNER"


def test_every_mapped_field_is_read_by_the_migration():
    """A field the change log maps must be a column source.read() returns (or a list it looks up)."""
    from farmer_profile import source
    read = source.FARMERS + " ".join(("phone_no phone_type disabled land_id ownership_type total_land_area",
                                      "certficate_provided year_of_acquisition polygon_data current_land_use",
                                      "soil_fertility means_of_acquisition remark kebele_code crop season collected_gc",
                                      "collected_ec is_diseased illnesses kinds value id_type status"))
    special = {"language", "import_source", "enumerator", "region", "zone", "woreda", "kebele", "incomes",
               "land_kebele"}
    for model, fields in G.FIELDS.items():
        for field, (_, target) in fields.items():
            assert target in special or target in read, (model, field, target)
