"""Garage (S3): client, listing, parallel uploader, check."""
import base64
import hashlib
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import die, log
from .manifest import Photo, read_manifest, save_summary, write_csv

STATUSES = ("uploaded", "already", "replaced", "different", "failed")
RESULT_HEADER = ["partner_id", "object_key", "status", "detail"]


def connect(workers):
    """(client, bucket); exits 2 if settings or the bucket are wrong."""
    import boto3
    from botocore.config import Config

    missing = [n for n in ("GARAGE_ENDPOINT", "GARAGE_ACCESS_KEY_ID", "GARAGE_SECRET_ACCESS_KEY") if not os.environ.get(n)]
    if missing:
        die(f"not set: {', '.join(missing)}")
    s3 = boto3.client(
        "s3", endpoint_url=os.environ["GARAGE_ENDPOINT"], region_name=os.environ.get("GARAGE_REGION", "us-east-1"),
        aws_access_key_id=os.environ["GARAGE_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["GARAGE_SECRET_ACCESS_KEY"],
        config=Config(s3={"addressing_style": "path"}, signature_version="s3v4",
                      retries={"max_attempts": 5, "mode": "standard"}, max_pool_connections=workers + 4))
    bucket = os.environ.get("GARAGE_BUCKET", "documents")
    try:
        s3.head_bucket(Bucket=bucket)
    except Exception as e:  # noqa: BLE001
        die(f"bucket {bucket} at {os.environ['GARAGE_ENDPOINT']}: {e}")
    return s3, bucket


def listing(s3, bucket):
    """{key: (size, md5)} under the prefix: one request per 1,000 objects, not one per photo."""
    prefix = os.environ.get("PHOTO_PREFIX", "farmer-profile/photo/")
    have = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for o in page.get("Contents", []):
            have[o["Key"]] = (o["Size"], o["ETag"].strip('"'))
    return have


def same(found, p: Photo):
    return found == (p.size, p.md5)  # a single PUT's ETag is the object's MD5


class Uploader:
    """Parallel uploads, at most 2 x workers photos in memory."""

    def __init__(self, a, s3, bucket):
        self.s3, self.bucket, self.overwrite = s3, bucket, a.overwrite
        self.have = listing(s3, bucket)
        self.pool = ThreadPoolExecutor(a.workers)
        self.slots = threading.BoundedSemaphore(a.workers * 2)
        self.results, self.lock = [], threading.Lock()
        self.started = time.monotonic()

    def submit(self, p: Photo, data):
        """data: the bytes, or a callable that reads them (called only if an upload is needed)."""
        self.slots.acquire()
        self.pool.submit(self._one, p, data).add_done_callback(lambda _: self.slots.release())

    def _one(self, p, data):
        found = self.have.get(p.object_key)
        if same(found, p):
            status, detail = "already", ""
        elif found and not self.overwrite:
            status, detail = "different", f"Garage has {found[0]} bytes, md5 {found[1]}; not replaced (--overwrite)"
        else:
            try:
                self._put(p, data() if callable(data) else data)
                status, detail = ("replaced" if found else "uploaded"), ""
            except Exception as e:  # noqa: BLE001
                status, detail = "failed", f"{type(e).__name__}: {e}"
        with self.lock:
            self.results.append((p.partner_id, p.object_key, status, detail))
            if len(self.results) % 5000 == 0:
                log(f"uploaded {len(self.results)}")

    def _put(self, p, body):
        if hashlib.md5(body).hexdigest() != p.md5:
            raise ValueError("file changed since export")
        # Content-MD5: Garage refuses the upload if a byte changed on the way
        etag = self.s3.put_object(
            Bucket=self.bucket, Key=p.object_key, Body=body, ContentType=p.content_type,
            ContentMD5=base64.b64encode(bytes.fromhex(p.md5)).decode(),
            CacheControl="max-age=31536000, public",
            Metadata={"sha256": p.sha256, "odoo-partner-id": str(p.partner_id),
                      "odoo-attachment-id": str(p.attachment_id)})["ETag"].strip('"')
        if etag != p.md5:
            raise ValueError(f"Garage stored md5 {etag}")

    def finish(self, run: Path) -> int:
        self.pool.shutdown(wait=True)
        write_csv(run / f"upload-{datetime.now():%Y%m%d-%H%M%S}.csv", self.results, RESULT_HEADER)
        counts = {s: sum(r[2] == s for r in self.results) for s in STATUSES}
        save_summary(run, "upload", {"bucket": self.bucket, "photos": len(self.results), **counts,
                                     "seconds": round(time.monotonic() - self.started, 1)})
        return 1 if counts["different"] or counts["failed"] else 0


def upload(a, run: Path) -> int:
    up = Uploader(a, *connect(a.workers))
    for p in read_manifest(run):
        up.submit(p, lambda f=run / p.file: f.read_bytes())
    return up.finish(run)


def check(a, run: Path) -> int:
    s3, bucket = connect(a.workers)
    have, photos = listing(s3, bucket), read_manifest(run)
    bad = []
    for p in photos:
        found = have.get(p.object_key)
        if not found:
            bad.append((p.partner_id, p.object_key, "missing", ""))
        elif not same(found, p):
            bad.append((p.partner_id, p.object_key, "different", f"{found[0]} bytes, md5 {found[1]}"))
    write_csv(run / f"check-{datetime.now():%Y%m%d-%H%M%S}.csv", bad, RESULT_HEADER)
    missing = sum(b[2] == "missing" for b in bad)
    save_summary(run, "check", {"bucket": bucket, "photos": len(photos), "ok": len(photos) - len(bad),
                                "missing": missing, "different": len(bad) - missing})
    if not bad:
        log("Check passed: every exported photo is in Garage, identical.")
    return 1 if bad else 0
