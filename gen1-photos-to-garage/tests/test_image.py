import base64

import pytest
import io
import os

from gen1_photos.image import MAX_BYTES, MAX_SIDE, shrink, to_image
from PIL import Image

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x01" * 50 + b"\xff\xd9"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 40


@pytest.mark.parametrize("data, ext, ctype", [
    (JPEG, "jpg", "image/jpeg"), (PNG, "png", "image/png"), (WEBP, "webp", "image/webp"),
    (b"GIF89a" + b"\x00" * 10, "gif", "image/gif"),
    (b"\x00\x00\x00\x18ftypheic" + b"\x00" * 10, "heic", "image/heic"),
    (b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>', "svg", "image/svg+xml"),
])
def test_raw_bytes_are_kept_as_they_are(data, ext, ctype):
    assert to_image(data) == (data, ext, ctype, False)


def test_base64_is_decoded():
    assert to_image(base64.b64encode(JPEG)) == (JPEG, "jpg", "image/jpeg", True)


def test_base64_with_line_breaks_and_data_uri_is_decoded():
    assert to_image(base64.encodebytes(PNG))[0] == PNG
    assert to_image(b"data:image/png;base64," + base64.b64encode(PNG))[:2] == (PNG, "png")


@pytest.mark.parametrize("junk", [b"hello world", b"\x00\x01\x02\x03" * 8, base64.b64encode(b"not an image"), b""])
def test_not_an_image_is_refused(junk):
    assert to_image(junk) is None


def _image(fmt, w, h, mode="RGB", noise=True, **kw):
    im = Image.frombytes(mode, (w, h), os.urandom(w * h * len(mode))) if noise else Image.new(mode, (w, h), "gray")
    out = io.BytesIO()
    im.save(out, fmt, **kw)
    return out.getvalue()


def test_big_photo_is_shrunk_to_gen2_limits_without_cropping():
    data, w, h = shrink(_image("JPEG", 1920, 1440))
    im = Image.open(io.BytesIO(data))
    assert im.format == "JPEG" and (im.width, im.height) == (w, h)
    assert max(w, h) <= MAX_SIDE and len(data) <= MAX_BYTES
    assert abs(w / h - 4 / 3) < 0.01


def test_small_jpeg_is_left_alone():
    small = _image("JPEG", 300, 400, noise=False)
    assert shrink(small) == (small, 300, 400)


def test_png_with_transparency_becomes_jpeg():
    data, w, h = shrink(_image("PNG", 200, 300, "RGBA"))
    assert Image.open(io.BytesIO(data)).format == "JPEG" and (w, h) == (200, 300)


def test_exif_rotation_is_applied():
    im = Image.new("RGB", (400, 200), "gray")
    exif = Image.Exif()
    exif[274] = 6  # rotate 90 degrees clockwise to display
    out = io.BytesIO()
    im.save(out, "JPEG", exif=exif)
    assert shrink(out.getvalue())[1:] == (200, 400)


def test_unopenable_image_is_refused():
    assert shrink(b"GIF89a" + b"\x00" * 30) is None
