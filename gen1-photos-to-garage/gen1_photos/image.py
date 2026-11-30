"""What image a stored value holds."""
import base64
import binascii
import re

FORMATS = [  # (test on the first bytes, extension, content type)
    (lambda b: b[:3] == b"\xff\xd8\xff", "jpg", "image/jpeg"),
    (lambda b: b[:8] == b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP", "webp", "image/webp"),
    (lambda b: b[:6] in (b"GIF87a", b"GIF89a"), "gif", "image/gif"),
    (lambda b: b[:2] == b"BM", "bmp", "image/bmp"),
    (lambda b: b[:4] in (b"II*\x00", b"MM\x00*"), "tif", "image/tiff"),
    (lambda b: b[4:8] == b"ftyp" and b[8:12] in (b"heic", b"heix", b"mif1", b"msf1"), "heic", "image/heic"),
    (lambda b: b"<svg" in b[:1024].lower(), "svg", "image/svg+xml"),
]


def sniff(data: bytes):
    """(extension, content type), or None if not an image."""
    for test, ext, ctype in FORMATS:
        if test(data):
            return ext, ctype
    return None


def to_image(raw: bytes):
    """(bytes, ext, content type, was_base64), or None. Decodes base64 and data: URIs."""
    found = sniff(raw)
    if found:
        return raw, *found, False
    text = re.sub(rb"\s+", b"", raw)
    if text[:5].lower() == b"data:":
        text = text.partition(b",")[2]
    try:
        decoded = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return None
    found = sniff(decoded)
    return (decoded, *found, True) if found else None
