"""Local testing only: adds sample farmers with photos to a farmer profile (Odoo) over XML-RPC.
Photos are stored in the database (ir_attachment.location=db), as in Gen1 prod. Rerunnable.

  python seed_sample_farmers.py [IMAGE ...] [--url ...] [--db ...] [--user ...] [--password ...]
"""
import argparse
import base64
import sys
import xmlrpc.client
from pathlib import Path

# Made-up people, one per image
SAMPLES = [
    {"given_name": "Abebe", "family_name": "Kebede", "gf_name_eng": "Tesfaye", "gender": "male", "birthdate": "1980-03-14"},
    {"given_name": "Almaz", "family_name": "Haile", "gf_name_eng": "Bekele", "gender": "female", "birthdate": "1987-09-02"},
    {"given_name": "Tadesse", "family_name": "Girma", "gf_name_eng": "Alemu", "gender": "male", "birthdate": "1975-11-21"},
    {"given_name": "Meseret", "family_name": "Tadesse", "gf_name_eng": "Worku", "gender": "female", "birthdate": "1992-01-30"},
    {"given_name": "Bekele", "family_name": "Mulugeta", "gf_name_eng": "Ayele", "gender": "male", "birthdate": "1969-06-08"},
]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("images", nargs="*", type=Path, help="default: dev/sample-images/*")
    ap.add_argument("--url", default="http://localhost:8069")
    ap.add_argument("--db", default="socialregistrydb")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="admin")
    a = ap.parse_args()
    a.images = a.images or sorted((Path(__file__).parent / "sample-images").iterdir())
    if len(a.images) > len(SAMPLES):
        sys.exit(f"at most {len(SAMPLES)} images")

    uid = xmlrpc.client.ServerProxy(f"{a.url}/xmlrpc/2/common").authenticate(a.db, a.user, a.password, {})
    if not uid:
        sys.exit("login refused")
    rpc = xmlrpc.client.ServerProxy(f"{a.url}/xmlrpc/2/object", allow_none=True)

    def call(model, method, *args, **kw):
        return rpc.execute_kw(a.db, uid, a.password, model, method, list(args), kw)

    call("ir.config_parameter", "set_param", "ir_attachment.location", "db")

    # Any woreda with its zone and region
    place = {}
    woreda = call("g2p.woreda", "search_read", [], fields=["id"], limit=1)
    if woreda:
        place["woreda"] = woreda[0]["id"]
        w = call("g2p.woreda", "read", [woreda[0]["id"]])[0]
        for parent in ("zone", "region", "zone_id", "region_id"):
            if isinstance(w.get(parent), list):
                place[parent.removesuffix("_id")] = w[parent][0]
        z = place.get("zone") and call("g2p.zone", "read", [place["zone"]])[0]
        for parent in ("region", "region_id"):
            if z and "region" not in place and isinstance(z.get(parent), list):
                place["region"] = z[parent][0]

    for image, person in zip(a.images, SAMPLES, strict=False):
        values = dict(person, **place,
                      name=f"{person['given_name']} {person['family_name']} {person['gf_name_eng']}",
                      is_registrant=True, is_group=False, is_farmer="yes",
                      state="approved", image_1920=base64.b64encode(image.read_bytes()).decode())
        found = call("res.partner", "search", [["name", "=", values["name"]], ["is_registrant", "=", True]], limit=1)
        if found:
            call("res.partner", "write", found, values)
            pid, verb = found[0], "updated"
        else:
            pid, verb = call("res.partner", "create", values), "created"

        if not call("res.partner", "read", [pid], fields=["unique_id"])[0]["unique_id"]:
            call("res.partner", "write", [pid], {"unique_id": f"{9_000_000_000 + pid}"})
        tasks = call("g2p.que.background.task", "search",
                     [["worker_type", "=", "id_generation_request_worker"], ["task_status", "=", "PENDING"]])
        for t in call("g2p.que.background.task", "read", tasks, fields=["worker_payload"]):
            if (t["worker_payload"] or {}).get("registrant_id") == pid:
                call("g2p.que.background.task", "write", [t["id"]], {"task_status": "COMPLETED"})
        farmer_id = call("res.partner", "read", [pid], fields=["farmer_id"])[0]["farmer_id"]
        print(f"{verb} farmer {pid} {farmer_id} {values['name']} with photo {image.name}")


if __name__ == "__main__":
    main()
