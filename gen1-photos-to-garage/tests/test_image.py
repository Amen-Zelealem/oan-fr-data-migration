import base64

import pytest
from gen1_photos.image import to_image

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
