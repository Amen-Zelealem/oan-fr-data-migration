"""The run folder's files: manifest.csv, the result CSVs, summary.json."""
import csv
import json
import os
import uuid
from dataclasses import astuple, dataclass, fields
from pathlib import Path

from . import log

# Same as farmer_profile/transform.py, so gen2_farmer_id matches migrate.py
NAMESPACE = uuid.UUID("5b0c7f0e-6f43-4c2e-9a39-6d0f0a7c2f11")


@dataclass
class Photo:
    partner_id: int
    farmer_id: str
    attachment_id: int
    gen2_farmer_id: str
    document_id: str
    object_key: str
    file: str
    content_type: str
    size: int
    md5: str
    sha256: str
    stored_in: str  # db | filestore
    was_base64: bool
    odoo_write_date: str
    # The Gen1 original, kept in the archive (object_key .. sha256 above are the Gen2 photo)
    original_key: str
    original_file: str
    original_content_type: str
    original_size: int
    original_md5: str
    original_sha256: str
    width: int  # of the Gen2 photo (0 when there is none)
    height: int

    def objects(self):
        """The objects Garage gets for this farmer: the Gen2 photo (when there is one), then the original."""
        return [o for o in self.all_objects() if o.key]

    def all_objects(self):
        """Both objects, in that order; the Gen2 photo's key is empty when it could not be made."""
        return [Obj(self.partner_id, self.attachment_id, self.object_key, self.file, self.content_type,
                    self.size, self.md5, self.sha256),
                Obj(self.partner_id, self.attachment_id, self.original_key, self.original_file,
                    self.original_content_type, self.original_size, self.original_md5, self.original_sha256)]


@dataclass(frozen=True)
class Obj:
    """One object in Garage."""
    partner_id: int
    attachment_id: int
    key: str
    file: str
    content_type: str
    size: int
    md5: str
    sha256: str


def prefixes():
    """(Gen2 photo prefix, original photo prefix)."""
    return (os.environ.get("PHOTO_PREFIX", "farmer-profile/photo/"),
            os.environ.get("ORIGINAL_PREFIX", "farmer-profile/photo-original/"))


HEADER = [f.name for f in fields(Photo)]


def object_key(prefix, partner_id, ext):
    return f"{prefix}{partner_id}.{ext}"


def gen2_ids(partner_id):
    """(Gen2 farmer id as migrate.py makes it, photo document id)."""
    return (str(uuid.uuid5(NAMESPACE, f"farmer-profile/farmer/{partner_id}")),
            str(uuid.uuid5(NAMESPACE, f"farmer-profile/photo/{partner_id}")))


def row_of(p: Photo):
    return [str(v) for v in astuple(p)]


def read_manifest(run: Path) -> list[Photo]:
    conv = {f.name: int if f.type is int else (lambda v: v == "True") if f.type is bool else str
            for f in fields(Photo)}
    with open(run / "manifest.csv", newline="", encoding="utf-8") as f:
        return [Photo(**{k: conv[k](v) for k, v in r.items()}) for r in csv.DictReader(f)]


def write_csv(path, rows, header):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def save_summary(run: Path, step, summary):
    path = run / "summary.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data[step] = summary
    path.write_text(json.dumps(data, indent=2))
    log(f"{step}: {summary}")
