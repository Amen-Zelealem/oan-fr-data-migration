"""Farmer profile's (Gen1) change log: what each logged field is in the rows the migration reads.

Gen1 logs changes in a database of its own (g2p_ati_change_tracking): g2p_change_log, one row
per change of one record (model, res_id, method, user, time, HTTP request), and
g2p_change_log_line, one row per field with its old and new value. The values are Odoo's
read() values as psycopg2 wrote them into text columns, so one value can look like
"(12,Amhara)" or "(12, 'Amhara')" (a many2one), "{3,4}" or "[3, 4]" (a many2many), "false"
(empty), "2024-05-01" or plain text. parse() reads all of them.

FIELDS says, for each Gen1 model and field, what it is in source.read()'s rows: a column
(the same name or another), or a list of names looked up by id. A field that is not here
has no Gen2 column: its lines stay in the archive only.

A "fast" log does not know the old value (Gen1 writes False): the value before it is the new
value of the line before it for the same field, when there is one.
"""
import re
from datetime import date, datetime

# kinds of value
STR, INT, FLOAT, BOOL, DATE, DATETIME, M2O, M2M = "str", "int", "float", "bool", "date", "datetime", "m2o", "m2m"

# model -> source.read() part its records are in
PARTS = {"res.partner": "farmers", "g2p.phone.number": "phones", "g2p.land.information": "lands",
         "g2p.crop.information": "crops", "g2p.group.membership": "memberships", "g2p.reg.id": "ids"}

_PARTNER = {
    **{f: (STR, f) for f in (
        "given_name", "family_name", "gf_name_eng", "first_name_amh", "family_name_amh", "gf_name_amh",
        "first_name_other", "family_name_other", "gf_name_other", "gender", "martial_status", "education",
        "is_disabled", "farming_type", "has_personal_phone", "has_national_id", "hh_is_household_head", "email",
        "farmer_id", "state", "rejection_reason", "odk_instance_id", "other_family_member_own_land",
        "other_farmer_in_hh", "is_farmer", "occupation", "address", "disabled_reason", "additional_g2p_info")},
    **{f: (INT, f) for f in ("age_int", "size_of_family", "number_of_children_in_family",
                             "number_of_males_in_family", "number_of_females_in_family")},
    **{f: (FLOAT, f) for f in ("partner_latitude", "partner_longitude")},
    **{f: (BOOL, f) for f in ("is_psnp_user", "father_included", "mother_included")},
    "birthdate": (DATE, "birthdate"), "registration_date": (DATE, "registration_date"),
    "disabled": (DATETIME, "disabled"),
    "primary_Language": (M2O, "language"), "rec_import_source": (M2O, "import_source"),
    "enumerator_id": (M2O, "enumerator"),
    "region": (M2O, "region"), "zone": (M2O, "zone"), "woreda": (M2O, "woreda"), "kebele": (M2O, "kebele"),
    "hh_income_type": (M2M, "incomes"),
}
FIELDS = {
    "res.partner": _PARTNER,
    "g2p.phone.number": {"phone_no": (STR, "phone_no"), "phone_type": (STR, "phone_type"),
                         "disabled": (DATETIME, "disabled")},
    "g2p.land.information": {
        **{f: (STR, f) for f in ("land_id", "ownership_type", "polygon_data", "current_land_use", "soil_fertility",
                                 "means_of_acquisition", "remark")},
        "total_land_area": (FLOAT, "total_land_area"), "certficate_provided": (BOOL, "certficate_provided"),
        "year_of_acquisition": (DATE, "year_of_acquisition"), "land_kebele": (M2O, "land_kebele")},
    "g2p.crop.information": {"crop": (M2O, "crop"), "season": (M2O, "season"), "collected_gc": (DATE, "collected_gc"),
                             "collected_ec": (STR, "collected_ec"), "is_diseased": (STR, "is_diseased"),
                             "illness_type": (M2M, "illnesses")},
    "g2p.group.membership": {"kind": (M2M, "kinds")},
    "g2p.reg.id": {"value": (STR, "value"), "id_type": (M2O, "id_type"), "status": (STR, "status")},
}
# Gen1's photo of a person, in five sizes: the largest is kept, once per distinct photo
IMAGE_KEPT = "image_1920"
IMAGE_RESIZED = re.compile(r"^(image|avatar)_(1024|512|256|128)$")

_EMPTY = {"", "false", "False", "None", "NULL"}


class Unparsed(ValueError):
    pass


def mapped(model, field) -> bool:
    return field in FIELDS.get(model, {})


def parse(text, kind):
    """A logged value as the type its column has. None is empty; Unparsed when it can't be read."""
    if text is None:
        return [] if kind == M2M else None
    t = text.strip()
    if kind == STR:
        return None if t in _EMPTY else text
    if kind == M2M:
        if t in _EMPTY or t in ("{}", "[]", "()"):
            return []
        if re.fullmatch(r"[\[\{\(]?\s*\d+(\s*,\s*\d+)*\s*,?\s*[\]\}\)]?", t):
            return [int(x) for x in re.findall(r"\d+", t)]
        raise Unparsed(t[:60])  # e.g. a fast log's commands
    if kind == BOOL:
        if t.lower() in ("true", "t"):
            return True
        if t.lower() in ("false", "f"):
            return False
        if t in _EMPTY:
            return None
        raise Unparsed(t[:60])
    if t in _EMPTY:
        return None
    try:
        if kind == M2O:
            m = re.match(r"^[\(\[]?\s*(\d+)\b", t)
            if not m:
                raise Unparsed(t[:60])
            return int(m.group(1))
        if kind == INT:
            return int(float(t))
        if kind == FLOAT:
            return float(t)
        if kind == DATE:
            return date.fromisoformat(t[:10])
        if kind == DATETIME:
            return datetime.fromisoformat(t.replace("T", " ")[:26])
    except ValueError as exc:
        raise Unparsed(t[:60]) from exc
    raise Unparsed(f"unknown kind {kind}")


class Lookups:
    """Gen1's lists, by id: what a many2one or many2many id is in source.read()'s rows."""

    LISTS = {"language": "g2p_lang", "import_source": "g2p_import_source", "crop": "g2p_crop", "season": "g2p_season",
             "incomes": "g2p_hh_income", "illnesses": "g2p_illness_type", "kinds": "g2p_group_membership_kind",
             "id_type": "g2p_id_type"}
    GEO = ("region", "zone", "woreda", "kebele")

    def __init__(self, conn):
        self.names, self.geo = {}, {}
        with conn.cursor() as cur:
            for key, table in self.LISTS.items():
                self.names[key] = dict(_all(cur, f"SELECT id, name FROM {table}"))
            for level in self.GEO:
                self.geo[level] = {i: (c, n) for i, c, n in _all(cur, f"SELECT id, code, name FROM g2p_{level}")}
            cur.execute("SELECT id, name, enumerator_user_id, data_collection_date, enum_latitude, enum_longitude, "
                        "enum_altitude, enum_accuracy FROM g2p_enumerator")
            self.enumerators = {r[0]: r[1:] for r in cur.fetchall()}
        conn.rollback()


def _all(cur, sql):
    cur.execute("SELECT to_regclass(%s)", (sql.split(" FROM ")[1].split()[0],))
    if cur.fetchone()[0] is None:
        return []
    cur.execute(sql)
    return cur.fetchall()


ENUMERATOR = ("enumerator_name", "enumerator_user_id", "data_collection_date", "enum_latitude", "enum_longitude",
              "enum_altitude", "enum_accuracy")


def put(row, target, value, look: Lookups, part, data, res_id):
    """Set one Gen1 field's value (parsed) in source.read()'s row, the way read() would have it."""
    if target in Lookups.GEO:
        code, name = look.geo[target].get(value, (None, None)) if value else (None, None)
        row[f"{target}_code"], row[f"{target}_name"] = code, name
    elif target == "land_kebele":
        row["kebele_code"] = look.geo["kebele"].get(value, (None, None))[0] if value else None
    elif target == "enumerator":
        values = look.enumerators.get(value, (None,) * 7) if value else (None,) * 7
        row.update(zip(ENUMERATOR, values))
    elif target in ("language", "import_source", "crop", "season", "id_type"):
        row[target] = look.names[target].get(value) if value else None
    elif target in ("illnesses", "kinds"):
        names = sorted(look.names[target].get(i) or "" for i in value)
        row[target] = ",".join(n for n in names if n) or None
    elif target == "incomes":
        data["incomes"] = [r for r in data["incomes"] if r["partner_id"] != res_id] + \
                          [{"partner_id": res_id, "name": look.names["incomes"].get(i)} for i in value]
    else:
        row[target] = value


def group_key(log):
    """Changes made in one Gen1 request are one version; without a request id, one user's in one minute."""
    if log["http_request_id"]:
        return ("request", log["http_request_id"])
    at = log["changed_at"]
    return ("minute", log["gen1_user_id"], at.replace(second=0, microsecond=0) if at else None)


# Gen1 users -> change_request_source in Gen2
def source_of(user: dict | None) -> str:
    """AGENT_PORTAL for a portal user (a service-provider agent), PARTNER for the superuser and
    OdooBot (scripts, imports, scheduled jobs) and for an unknown user, STAFF_PORTAL for staff."""
    if not user:
        return "PARTNER"
    if user.get("share"):
        return "AGENT_PORTAL"
    if user["id"] in (1, 2) or user.get("login") in ("__system__", "admin"):
        return "PARTNER"
    return "STAFF_PORTAL"
