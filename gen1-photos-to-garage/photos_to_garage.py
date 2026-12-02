"""Gen1 farmer photos: binary in the Odoo database -> image files -> Garage.

  run     export + upload in one streaming pass
  export  database -> image files + manifest.csv (read only)
  upload  a run folder's files -> Garage
  check   a run folder's manifest against Garage

Env: SOURCE_DSN, GARAGE_ENDPOINT, GARAGE_ACCESS_KEY_ID, GARAGE_SECRET_ACCESS_KEY,
     GARAGE_REGION (us-east-1), GARAGE_BUCKET (documents), PHOTO_PREFIX (farmer-profile/photo/),
     ORIGINAL_PREFIX (farmer-profile/photo-original/)
Exit: 0 clean, 1 issues, 2 setup error. See README.md.
"""
import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from gen1_photos import die, log
from gen1_photos.garage import Uploader, check, connect, upload
from gen1_photos.source import export


def run_all(a, run):
    """Export and upload together: each photo is uploaded from memory as soon as it is read."""
    up = Uploader(a, *connect(a.workers))
    return export(a, run, on_photo=up.submit) | up.finish(run)


STEPS = {"run": run_all, "export": export, "upload": upload, "check": check}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=list(STEPS))
    ap.add_argument("--run", help="run folder (upload, check)")
    ap.add_argument("--out", default=os.environ.get("REPORT_DIR", "out"), help="where new run folders go")
    ap.add_argument("--ids", nargs="+", help="only these Odoo partner ids")
    ap.add_argument("--limit", type=int, help="only the first N photos")
    ap.add_argument("--filestore", help="Odoo filestore folder of this database, for photos not in the database")
    ap.add_argument("--workers", type=int, default=16, help="parallel uploads (default 16)")
    ap.add_argument("--overwrite", action="store_true", help="replace an object in Garage that differs")
    a = ap.parse_args()

    if a.step in ("upload", "check"):
        if not a.run:
            ap.error(f"{a.step} needs --run")
        if not (Path(a.run) / "manifest.csv").is_file():
            die(f"no manifest.csv in {a.run}")
    run = Path(a.run) if a.run else Path(a.out) / f"photos-{datetime.now():%Y%m%d-%H%M%S}"
    run.mkdir(parents=True, exist_ok=True)
    log(f"run folder {run}")
    sys.exit(STEPS[a.step](a, run))


if __name__ == "__main__":
    main()
