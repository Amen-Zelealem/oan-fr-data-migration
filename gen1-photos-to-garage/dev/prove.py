"""Independent proof of a run: shares no code with the tool.

For every photo in the run's manifest:
  1. PostgreSQL hashes the stored value itself (sha256 of db_datas)
  2. the original's file on disk is hashed
  3. the original is downloaded back from Garage and hashed: it must equal the database value
  4. the Gen2 photo is downloaded and must be a JPEG of at most 750 px and 100 KB
  5. optionally, the original is matched to an original image file (--originals DIR)
Writes proof.html (with the photos) into the run folder. Exit 0 only if every check passes.

  python prove.py --run out/photos-<date-time> [--originals ../images]
"""
import argparse
import base64
import csv
import hashlib
import html
import io
import json
import os
import sys
from pathlib import Path

import boto3
import psycopg2
from botocore.config import Config
from PIL import Image

STORED = """
SELECT p.name, p.farmer_id, p.unique_id, a.res_field, a.mimetype, octet_length(a.db_datas),
       encode(sha256(a.db_datas), 'hex'), a.db_datas
  FROM ir_attachment a JOIN res_partner p ON p.id = a.res_id
 WHERE a.id = %s
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--originals")
    a = ap.parse_args()
    run = Path(a.run)
    photos = list(csv.DictReader(open(run / "manifest.csv", encoding="utf-8")))
    originals = {hashlib.sha256(f.read_bytes()).hexdigest(): f.name
                 for f in Path(a.originals).iterdir() if f.is_file()} if a.originals else {}

    db = psycopg2.connect(os.environ["SOURCE_DSN"])
    db.set_session(readonly=True)
    s3 = boto3.client("s3", endpoint_url=os.environ["GARAGE_ENDPOINT"],
                      region_name=os.environ.get("GARAGE_REGION", "us-east-1"),
                      aws_access_key_id=os.environ["GARAGE_ACCESS_KEY_ID"],
                      aws_secret_access_key=os.environ["GARAGE_SECRET_ACCESS_KEY"],
                      config=Config(s3={"addressing_style": "path"}))
    bucket = os.environ.get("GARAGE_BUCKET", "documents")

    rows, all_ok = [], True
    for m in photos:
        with db.cursor() as cur:
            cur.execute(STORED, (int(m["attachment_id"]),))
            name, farmer_id, unique_id, res_field, mimetype, db_len, db_sha, db_datas = cur.fetchone()
        if m["was_base64"] == "True":  # stored as text: compare with what it decodes to
            db_sha = hashlib.sha256(base64.b64decode(bytes(db_datas))).hexdigest()
        file_sha = hashlib.sha256((run / m["original_file"]).read_bytes()).hexdigest()
        obj = s3.get_object(Bucket=bucket, Key=m["original_key"])
        body = obj["Body"].read()
        g_sha = hashlib.sha256(body).hexdigest()
        # cannot_shrink: only the original is archived, there is no Gen2 photo
        gen2_body = s3.get_object(Bucket=bucket, Key=m["object_key"])["Body"].read() if m["object_key"] else b""
        image, image_err, gen2_ok = None, "", False
        try:
            img = Image.open(io.BytesIO(body))
            img.load()
            image = f"{img.format} {img.width}x{img.height}"
            if gen2_body:
                small = Image.open(io.BytesIO(gen2_body))
                small.load()
                gen2_ok = small.format == "JPEG" and max(small.size) <= 750 and len(gen2_body) <= 100 * 1024
                image += f" -> Gen2 {small.format} {small.width}x{small.height}, {len(gen2_body):,} bytes"
        except Exception as e:  # noqa: BLE001
            image_err = str(e)
        checks = {
            "farmer_id is FR-<unique_id>": bool(unique_id) and farmer_id == f"FR-{unique_id}" == m["farmer_id"],
            "attachment is the original (image_1920)": res_field == "image_1920",
            "original file = database": file_sha == db_sha,
            "original in Garage = database": g_sha == db_sha,
            "original content type": obj["ContentType"] == m["original_content_type"],
            "original opens as an image": image is not None,
        }
        if m["object_key"]:
            checks["Gen2 photo is a JPEG, <= 750 px, <= 100 KB"] = gen2_ok
            checks["Gen2 photo = manifest"] = hashlib.sha256(gen2_body).hexdigest() == m["sha256"]
        if originals:
            checks["matches an original file"] = g_sha in originals
        ok = all(checks.values())
        all_ok &= ok
        rows.append({"partner_id": m["partner_id"], "name": name, "farmer_id": farmer_id,
                     "gen2_farmer_id": m["gen2_farmer_id"], "key": m["object_key"], "original_key": m["original_key"], "size": len(body),
                     "gen2_src": f"data:image/jpeg;base64,{base64.b64encode(gen2_body).decode()}" if gen2_body else "",
                     "content_type": obj["ContentType"], "image": image or f"ERROR {image_err}",
                     "db_sha": db_sha, "garage_sha": g_sha, "original": originals.get(g_sha, ""),
                     "checks": checks, "ok": ok,
                     "src": f"data:{obj['ContentType']};base64,{base64.b64encode(body).decode()}"})

    issues = list(csv.DictReader(open(run / "issues.csv", encoding="utf-8")))
    summary = json.loads((run / "summary.json").read_text())
    for r in rows:
        print(("PASS" if r["ok"] else "FAIL"), r["partner_id"], r["farmer_id"], r["name"], r["key"], r["original_key"],
              r["image"], f"sha256 {r['garage_sha'][:16]}…", f"= {r['original']}" if r["original"] else "")
        for c, v in r["checks"].items():
            if not v:
                print("   failed:", c)
    for i in issues:
        print("ISSUE", i["partner_id"], i["issue"], i["detail"])
    (run / "proof.html").write_text(page(rows, issues, summary, all_ok), encoding="utf-8")
    print(f"\n{sum(r['ok'] for r in rows)}/{len(rows)} photos proven. Report: {run / 'proof.html'}")
    sys.exit(0 if all_ok and rows else 1)


def page(rows, issues, summary, all_ok):
    e = html.escape
    cards = "".join(f"""
<div class="card {'ok' if r['ok'] else 'bad'}">
  <img src="{r['gen2_src']}" alt="">
  <h3>{e(r['name'])}</h3>
  <dl>
    <dt>Farmer ID</dt><dd>{e(r['farmer_id'] or '')}</dd>
    <dt>Odoo partner</dt><dd>{e(r['partner_id'])}</dd>
    <dt>Gen2 farmer id</dt><dd class="mono">{e(r['gen2_farmer_id'])}</dd>
    <dt>Gen2 photo key</dt><dd class="mono">{e(r['key'])}</dd>
    <dt>Original key</dt><dd class="mono">{e(r['original_key'])}</dd>
    <dt>Original</dt><dd>{e(r['image'])}; original {r['size']:,} bytes, {e(r['content_type'])}</dd>
    <dt>SHA-256 in DB</dt><dd class="mono">{r['db_sha'][:32]}…</dd>
    <dt>SHA-256 of original in Garage</dt><dd class="mono">{r['garage_sha'][:32]}…</dd>
    {f"<dt>Original file</dt><dd>{e(r['original'])}</dd>" if r['original'] else ""}
  </dl>
  <ul>{''.join(f"<li class={'y' if v else 'n'}>{'✓' if v else '✗'} {e(c)}</li>" for c, v in r['checks'].items())}</ul>
</div>""" for r in rows)
    issue_rows = "".join(f"<tr><td>{e(i['partner_id'])}</td><td>{e(i['issue'])}</td><td>{e(i['detail'])}</td></tr>"
                         for i in issues) or "<tr><td colspan=3>none</td></tr>"
    ex, up = summary.get("export", {}), summary.get("upload", {})
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Photo Migration Proof</title><style>
:root{{--bg:#f7f7f5;--card:#fff;--fg:#1d1d1b;--mut:#6b6b66;--ok:#1f7a4d;--bad:#b42318;--line:#e4e4df}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161615;--card:#20201e;--fg:#ececea;--mut:#a3a39d;--ok:#4cc38a;--bad:#f97066;--line:#33332f}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;padding:24px 16px}}
main{{max-width:1100px;margin:auto}} h1{{margin:0 0 4px}} .mut{{color:var(--mut)}}
.verdict{{font-size:20px;font-weight:600;color:{'var(--ok)' if all_ok else 'var(--bad)'};margin:16px 0}}
.stats{{display:flex;gap:12px;flex-wrap:wrap}} .stat{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px}}
.stat b{{display:block;font-size:22px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px;margin:20px 0}}
.card{{background:var(--card);border:1px solid var(--line);border-top:4px solid var(--ok);border-radius:10px;padding:14px}}
.card.bad{{border-top-color:var(--bad)}} .card img{{width:100%;height:220px;object-fit:cover;border-radius:6px;background:var(--line)}}
dl{{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;font-size:13px}} dt{{color:var(--mut)}} dd{{margin:0;overflow-wrap:anywhere}}
.mono{{font-family:ui-monospace,monospace;font-size:12px}} ul{{list-style:none;padding:0;font-size:13px}} .y{{color:var(--ok)}} .n{{color:var(--bad)}}
table{{border-collapse:collapse;width:100%;background:var(--card)}} td,th{{border:1px solid var(--line);padding:6px 8px;text-align:left;font-size:13px}}
</style></head><body><main>
<h1>Gen1 photo migration: proof</h1>
<div class="mut">Every check is done independently of the migration tool: PostgreSQL hashes the stored value, the object is downloaded back from Garage and opened as an image; the Gen2 photo is checked against Gen2's size limits.</div>
<div class="verdict">{'✓ All photos proven identical, database → file → Garage' if all_ok else '✗ Some checks failed'}</div>
<div class="stats">
<div class="stat"><b>{ex.get('farmers_in_scope','')}</b>farmers in scope</div>
<div class="stat"><b>{ex.get('exported','')}</b>photos exported</div>
<div class="stat"><b>{up.get('uploaded',0)+up.get('already',0)+up.get('replaced',0)}</b>in Garage</div>
<div class="stat"><b>{sum(r['ok'] for r in rows)}/{len(rows)}</b>proven</div>
<div class="stat"><b>{len(issues)}</b>reported issues</div></div>
<div class="grid">{cards}</div>
<h2>Not exported (issues.csv)</h2>
<table><tr><th>Odoo partner</th><th>Issue</th><th>Detail</th></tr>{issue_rows}</table>
</main></body></html>"""


if __name__ == "__main__":
    main()
