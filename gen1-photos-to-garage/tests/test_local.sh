#!/usr/bin/env bash
# End-to-end test of photos_to_garage.py: a made-up Gen1 database, Garage v2.1.0, all in containers.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
# Git Bash on Windows
export MSYS_NO_PATHCONV=1
host() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi; }
NET=fpphoto-test
GARAGE_IMG=dxflrs/garage:v2.1.0
PG_IMG=postgres:16
PY_IMG=python:3.12-slim
cleanup() { docker rm -f fpphoto-db fpphoto-garage fpphoto-py >/dev/null 2>&1 || true; docker network rm $NET >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
docker network create $NET >/dev/null

# --- Gen1's database
docker run -d --name fpphoto-db --network $NET -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=gen1 $PG_IMG >/dev/null

# --- Garage, region us-east-1, bucket documents
CONF=$(mktemp)
cat > "$CONF" <<EOF
metadata_dir = "/var/lib/garage/meta"
data_dir = "/var/lib/garage/data"
db_engine = "lmdb"
replication_factor = 1
rpc_bind_addr = "[::]:3901"
rpc_public_addr = "127.0.0.1:3901"
rpc_secret = "$(openssl rand -hex 32)"
[s3_api]
s3_region = "us-east-1"
api_bind_addr = "[::]:3900"
root_domain = ".s3.garage.localhost"
[admin]
api_bind_addr = "[::]:3903"
admin_token = "$(openssl rand -base64 32)"
EOF
docker create --name fpphoto-garage --network $NET $GARAGE_IMG >/dev/null
docker cp "$(host "$CONF")" fpphoto-garage:/etc/garage.toml >/dev/null; rm -f "$CONF"
docker start fpphoto-garage >/dev/null
sleep 4
G() { docker exec fpphoto-garage /garage "$@"; }
NODE=$(G status 2>/dev/null | awk '/^[0-9a-f]{16}/{print $1; exit}')
G layout assign -z dc1 -c 1G "$NODE" >/dev/null
G layout apply --version 1 >/dev/null
G bucket create documents >/dev/null
KEY_OUT=$(G key create photo-migration)
KID=$(echo "$KEY_OUT" | awk -F': *' '/Key ID/{print $2}' | tr -d ' ')
KSK=$(echo "$KEY_OUT" | awk -F': *' '/Secret key/{print $2}' | tr -d ' ')
G bucket allow --read --write documents --key photo-migration >/dev/null

# --- the script, in a Python container
docker run -d --name fpphoto-py --network $NET -w /app \
  -e SOURCE_DSN="host=fpphoto-db dbname=gen1 user=odoo password=odoo" \
  -e GARAGE_ENDPOINT=http://fpphoto-garage:3900 -e GARAGE_ACCESS_KEY_ID="$KID" -e GARAGE_SECRET_ACCESS_KEY="$KSK" \
  $PY_IMG sleep infinity >/dev/null
docker exec fpphoto-py mkdir -p /app
docker cp "$(host "$HERE/photos_to_garage.py")" fpphoto-py:/app/ >/dev/null
docker cp "$(host "$HERE/gen1_photos")" fpphoto-py:/app/ >/dev/null
docker cp "$(host "$HERE/requirements.txt")" fpphoto-py:/app/ >/dev/null
docker exec fpphoto-py pip install --quiet --disable-pip-version-check --root-user-action=ignore -r /app/requirements.txt
until docker exec fpphoto-db pg_isready -U odoo -d gen1 >/dev/null 2>&1; do sleep 1; done; sleep 2

docker exec -i fpphoto-py python - <<'EOF'
import base64, hashlib, json, os, subprocess, sys
from pathlib import Path
import boto3, psycopg2
from botocore.config import Config

res = []
def ok(name, cond):
    res.append(bool(cond)); print(("PASS: " if cond else "FAIL: ") + name, flush=True)

def script(*args):
    r = subprocess.run([sys.executable, "photos_to_garage.py", *args], capture_output=True, text=True)
    if r.returncode not in (0, 1):
        print(r.stdout, r.stderr)
    return r.returncode, r.stdout + r.stderr

import io
from PIL import Image
def make(fmt, w, h, mode="RGB"):
    im = Image.frombytes(mode, (w, h), os.urandom(w * h * len(mode)))  # noise: does not compress
    out = io.BytesIO(); im.save(out, fmt); return out.getvalue()
JPG = make("JPEG", 1920, 1440)       # larger than Gen2 allows, in pixels and bytes
PNG = make("PNG", 500, 700, "RGBA")  # with transparency
WEBP = make("WEBP", 300, 400)
GIF = b"GIF89a" + b"\x00" * 30      # looks like an image, cannot be opened
sha1 = lambda b: hashlib.sha1(b).hexdigest()

# --- Gen1
db = psycopg2.connect(os.environ["SOURCE_DSN"]); db.autocommit = True
c = db.cursor()
c.execute("""CREATE TABLE res_partner (id int PRIMARY KEY, farmer_id varchar, is_registrant bool, is_group bool, active bool);
             CREATE TABLE ir_attachment (id serial PRIMARY KEY, res_model varchar, res_field varchar, res_id int,
               mimetype varchar, checksum varchar, store_fname varchar, db_datas bytea, write_date timestamp DEFAULT now())""")
farmers = [(101, "FR-101", True, False, True), (102, "FR-102", True, False, True), (103, "FR-103", True, False, True),
           (104, None, True, False, True), (105, None, True, False, True), (106, None, True, False, True),
           (107, None, True, False, False),   # archived
           (108, None, True, True, True),     # a group
           (109, None, True, False, True),    # no photo
           (110, None, True, False, True)]    # an image Pillow cannot open
c.executemany("INSERT INTO res_partner VALUES (%s,%s,%s,%s,%s)", farmers)
B64 = base64.b64encode(PNG)
fs_name = "ab/" + sha1(WEBP)
att = [(101, "image_1920", "image/jpeg", sha1(JPG), None, JPG),        # raw bytes in the database
       (101, "image_128", "image/jpeg", sha1(b"small"), None, b"small"),  # Odoo's resized copy
       (102, "image_1920", "image/png", sha1(B64), None, B64),        # base64 text in the database
       (103, "image_1920", "image/webp", sha1(WEBP), fs_name, None),  # in the filestore
       (104, "image_1920", "image/jpeg", "0" * 40, None, JPG),        # damaged: checksum differs
       (105, "image_1920", "image/jpeg", sha1(b"%PDF-1.4 x"), None, b"%PDF-1.4 x"),  # not an image
       (106, "image_1920", "image/jpeg", "f" * 40, "ff/gone", None),  # file not in the filestore
       (107, "image_1920", "image/jpeg", sha1(JPG), None, JPG),
       (108, "image_1920", "image/jpeg", sha1(JPG), None, JPG),
       (110, "image_1920", "image/gif", sha1(GIF), None, GIF)]
c.executemany("""INSERT INTO ir_attachment (res_model, res_id, res_field, mimetype, checksum, store_fname, db_datas)
                 VALUES ('res.partner', %s, %s, %s, %s, %s, %s)""", att)
fs = Path("/filestore"); (fs / "ab").mkdir(parents=True); (fs / fs_name).write_bytes(WEBP)

want = {101: (JPG, "jpg", "image/jpeg"), 102: (PNG, "png", "image/png"), 103: (WEBP, "webp", "image/webp")}

# --- export
code, out = script("export", "--out", "/out", "--filestore", "/filestore")
run = sorted(Path("/out").iterdir())[-1]
ok("export reports the issues (exit 1)", code == 1)
import csv
man = {int(r["partner_id"]): r for r in csv.DictReader((run / "manifest.csv").open())}
ok("exports the 3 good photos, and the original of the one that cannot be shrunk", sorted(man) == [101, 102, 103, 110])
ok("farmer 110: the original is archived byte for byte, with no Gen2 photo",
   (run / man[110]["original_file"]).read_bytes() == GIF and man[110]["original_key"] == "farmer-profile/photo-original/110.gif"
   and man[110]["object_key"] == "" and man[110]["file"] == "" and man[110]["size"] == "0")
shrunk = {}
for pid, (data, ext, ctype) in want.items():
    f = run / man[pid]["original_file"]
    ok(f"farmer {pid}: the original is kept exactly ({ext}, {ctype})",
       f.read_bytes() == data and f.suffix == "." + ext and man[pid]["original_content_type"] == ctype)
    shrunk[pid] = (run / man[pid]["file"]).read_bytes()
    im = Image.open(io.BytesIO(shrunk[pid]))
    ok(f"farmer {pid}: Gen2 photo is a JPEG, <= 750 px, <= 100 KB, as the manifest says",
       im.format == "JPEG" and max(im.size) <= 750 and len(shrunk[pid]) <= 100 * 1024
       and (im.width, im.height) == (int(man[pid]["width"]), int(man[pid]["height"]))
       and man[pid]["object_key"] == f"farmer-profile/photo/{pid}.jpg"
       and man[pid]["original_key"] == f"farmer-profile/photo-original/{pid}.{ext}")
ok("framing is kept (no crop): 1920x1440 -> same 4:3", abs(int(man[101]["width"]) / int(man[101]["height"]) - 4 / 3) < 0.01)
ok("base64 photo marked decoded, filestore photo marked as such",
   man[102]["was_base64"] == "True" and man[103]["stored_in"] == "filestore" and man[101]["stored_in"] == "db")
iss = {int(r["partner_id"]): r["issue"] for r in csv.DictReader((run / "issues.csv").open())}
ok("damaged, non-image and missing photos are reported", iss == {104: "checksum_mismatch", 105: "not_an_image", 106: "no_data", 110: "cannot_shrink"})
s = json.loads((run / "summary.json").read_text())["export"]
ok("summary counts 8 farmers in scope, 4 originals exported, 3 Gen2 photos",
   s["farmers_in_scope"] == 8 and s["exported"] == 4 and s["gen2_photos"] == 3 and s["with_photo_row"] == 7)

# --- upload
code, out = script("upload", "--run", str(run))
ok("upload is clean (exit 0)", code == 0)
s3 = boto3.client("s3", endpoint_url=os.environ["GARAGE_ENDPOINT"], region_name="us-east-1",
                  aws_access_key_id=os.environ["GARAGE_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["GARAGE_SECRET_ACCESS_KEY"],
                  config=Config(s3={"addressing_style": "path"}))
for pid, (data, ext, ctype) in want.items():
    o = s3.get_object(Bucket="documents", Key=f"farmer-profile/photo/{pid}.jpg")
    ok(f"farmer {pid}: Garage has the Gen2 photo byte for byte, image/jpeg, with no public caching",
       o["Body"].read() == shrunk[pid] and o["ContentType"] == "image/jpeg" and "CacheControl" not in o)
    o = s3.get_object(Bucket="documents", Key=f"farmer-profile/photo-original/{pid}.{ext}")
    ok(f"farmer {pid}: Garage has the original byte for byte, {ctype}", o["Body"].read() == data and o["ContentType"] == ctype)
keys = sorted(o["Key"] for o in s3.list_objects_v2(Bucket="documents").get("Contents", []))
o = s3.get_object(Bucket="documents", Key="farmer-profile/photo-original/110.gif")
ok("farmer 110: Garage has the original, and no Gen2 photo", o["Body"].read() == GIF)
ok("nothing else in Garage", keys == sorted([f"farmer-profile/photo/{p}.jpg" for p in want] +
                                            [f"farmer-profile/photo-original/{p}.{e}" for p, (_, e, _) in want.items()] +
                                            ["farmer-profile/photo-original/110.gif"]))
code, _ = script("upload", "--run", str(run))
s = json.loads((run / "summary.json").read_text())["upload"]
ok("rerun uploads nothing (7 already there)", code == 0 and s["already"] == 7 and s["uploaded"] == 0)
code, out = script("check", "--run", str(run))
ok("check passes", code == 0 and "Check passed" in out)

# --- damage in Garage
s3.put_object(Bucket="documents", Key="farmer-profile/photo/101.jpg", Body=b"changed")
s3.delete_object(Bucket="documents", Key="farmer-profile/photo-original/102.png")
code, _ = script("check", "--run", str(run))
s = json.loads((run / "summary.json").read_text())["check"]
ok("check finds the changed and the missing one", code == 1 and s["different"] == 1 and s["missing"] == 1)
code, _ = script("upload", "--run", str(run))
s = json.loads((run / "summary.json").read_text())["upload"]
ok("upload adds the missing one, leaves the different one", code == 1 and s["uploaded"] == 1 and s["different"] == 1)
ok("the different one is not replaced", s3.get_object(Bucket="documents", Key="farmer-profile/photo/101.jpg")["Body"].read() == b"changed")
code, _ = script("upload", "--run", str(run), "--overwrite")
s = json.loads((run / "summary.json").read_text())["upload"]
ok("--overwrite replaces it", code == 0 and s["replaced"] == 1)
code, _ = script("check", "--run", str(run))
ok("final check passes", code == 0)

# --- one step, some farmers
code, _ = script("run", "--out", "/out2", "--ids", "102", "103", "--filestore", "/filestore")
run2 = sorted(Path("/out2").iterdir())[-1]
s = json.loads((run2 / "summary.json").read_text())
ok("run --ids does export + upload of those only", code == 0 and s["export"]["exported"] == 2 and s["upload"]["already"] == 4)

print(f"\n{sum(res)}/{len(res)} checks passed")
sys.exit(0 if all(res) else 1)
EOF
