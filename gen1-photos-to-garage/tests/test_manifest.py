import uuid
from pathlib import Path

from gen1_photos.manifest import HEADER, NAMESPACE, Photo, gen2_ids, object_key, read_manifest, row_of, write_csv


def test_object_key():
    assert object_key("farmer-profile/photo/", 42, "jpg") == "farmer-profile/photo/42.jpg"


def test_gen2_farmer_id_is_the_migrations():
    source = (Path(__file__).resolve().parents[2] / "farmer_profile" / "transform.py").read_text(encoding="utf-8")
    assert f'uuid.UUID("{NAMESPACE}")' in source
    assert 'f"farmer-profile/{kind}/{odoo_id}"' in source
    farmer, doc = gen2_ids(42)
    assert farmer == str(uuid.uuid5(NAMESPACE, "farmer-profile/farmer/42"))
    assert doc != farmer and gen2_ids(42) == (farmer, doc)


def test_manifest_round_trip(tmp_path):
    p = Photo(9, "", 172, *gen2_ids(9), "farmer-profile/photo/9.jpg", "photos/farmer-profile/photo/9.jpg",
              "image/jpeg", 4694, "a" * 32, "b" * 64, "db", True, "2026-11-30T15:00:00",
              "farmer-profile/photo-original/9.webp", "photos/farmer-profile/photo-original/9.webp",
              "image/webp", 9000, "c" * 32, "d" * 64, 300, 400)
    write_csv(tmp_path / "manifest.csv", [row_of(p)], HEADER)
    assert read_manifest(tmp_path) == [p]
    photo, original = p.objects()
    assert (photo.key, photo.md5, original.key, original.md5) == (p.object_key, "a" * 32, p.original_key, "c" * 32)
