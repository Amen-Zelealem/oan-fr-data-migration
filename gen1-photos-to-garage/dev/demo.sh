#!/usr/bin/env bash
# One-command demo on the local farmer profile (Odoo on localhost:8069, database in fp-db):
# seeds sample farmers with photos, starts a throwaway Garage, runs photos_to_garage.py
# run + check, then dev/prove.py. The run folder (with proof.html) is copied to out/. Local only.
#
#   ./dev/demo.sh                        with dev/sample-images
#   ./dev/demo.sh DIR                    with the images in DIR
#   KEEP=1 ./dev/demo.sh                 leave Garage running afterwards (port 3900)
set -euo pipefail
export MSYS_NO_PATHCONV=1
host() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi; }
HERE=$(cd "$(dirname "$0")/.." && pwd)
ORIG=$(cd "${1:-$HERE/dev/sample-images}" && pwd)

echo "== Sample farmers with photos (from $ORIG)"
PY=${PYTHON:-$(command -v python || command -v python3)}
imgs=(); for f in "$ORIG"/*; do imgs+=("$(host "$f")"); done
"$PY" "$(host "$HERE/dev/seed_sample_farmers.py")" "${imgs[@]}"
SRC=${SOURCE_CONTAINER:-fp-db}
NET=$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$SRC" | awk '{print $1}')
DB=$(docker exec "$SRC" printenv POSTGRES_DB); USER=$(docker exec "$SRC" printenv POSTGRES_USER)
PASS=$(docker exec "$SRC" printenv POSTGRES_PASSWORD)

cleanup() { [ -n "${KEEP:-}" ] || docker rm -f demo-garage >/dev/null 2>&1 || true; docker rm -f demo-py >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker rm -f demo-garage demo-py >/dev/null 2>&1 || true

echo "== Garage (throwaway, bucket documents)"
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
docker create --name demo-garage --network "$NET" -p 127.0.0.1:3900:3900 dxflrs/garage:v2.1.0 >/dev/null
docker cp "$(host "$CONF")" demo-garage:/etc/garage.toml >/dev/null; rm -f "$CONF"
docker start demo-garage >/dev/null; sleep 4
G() { docker exec demo-garage /garage "$@"; }
G layout assign -z dc1 -c 1G "$(G status 2>/dev/null | awk '/^[0-9a-f]{16}/{print $1; exit}')" >/dev/null
G layout apply --version 1 >/dev/null
G bucket create documents >/dev/null
K=$(G key create demo)
KID=$(echo "$K" | awk -F': *' '/Key ID/{print $2}' | tr -d ' '); KSK=$(echo "$K" | awk -F': *' '/Secret key/{print $2}' | tr -d ' ')
G bucket allow --read --write documents --key demo >/dev/null

echo "== Tool container"
docker run -d --name demo-py --network "$NET" -w /app \
  -e SOURCE_DSN="host=$SRC dbname=$DB user=$USER password=$PASS" \
  -e GARAGE_ENDPOINT=http://demo-garage:3900 -e GARAGE_ACCESS_KEY_ID="$KID" -e GARAGE_SECRET_ACCESS_KEY="$KSK" \
  python:3.12-slim sleep infinity >/dev/null
docker exec demo-py mkdir -p /app/dev /originals
for f in photos_to_garage.py gen1_photos requirements.txt dev/prove.py; do docker cp "$(host "$HERE/$f")" "demo-py:/app/$f" >/dev/null; done
[ -n "$ORIG" ] && for f in "$ORIG"/*; do docker cp "$(host "$f")" demo-py:/originals/ >/dev/null; done
docker exec demo-py pip install -q --disable-pip-version-check --root-user-action=ignore -r requirements.txt pillow==11.0.0

echo; echo "== 1. run: database -> files -> Garage"
docker exec demo-py python photos_to_garage.py run --out /out || true
RUN=$(docker exec demo-py sh -c 'ls -d /out/photos-* | tail -1')
echo; echo "== 2. check: manifest against Garage"
docker exec demo-py python photos_to_garage.py check --run "$RUN" || true
echo; echo "== 3. independent proof"
status=0
docker exec demo-py python dev/prove.py --run "$RUN" ${ORIG:+--originals /originals} || status=$?

mkdir -p "$HERE/../out"
docker cp "demo-py:$RUN" "$(host "$HERE/../out")/" >/dev/null
echo; echo "Run folder: out/$(basename "$RUN")   open out/$(basename "$RUN")/proof.html"
exit $status
