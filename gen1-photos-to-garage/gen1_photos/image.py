"""What image a stored value holds."""
import base64
import binascii
import io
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


# Gen2's farmer photo widget (FarmerPhotoWidget.tsx): height at most 750 px, JPEG quality 0.82,
# lowered until the file is at most 100 KB. Gen2 also crops to 4:5; we do not: a crop can cut off
# part of a face that was not centred.
MAX_SIDE = 750
MAX_BYTES = 100 * 1024
QUALITIES = (82, 74, 66, 58, 50, 42, 35)


def shrink(data: bytes):
    """The photo as Gen2 wants it: (JPEG bytes, width, height), or None if Pillow cannot open it.

    Same framing as the original (no crop), longest side at most 750 px, at most 100 KB.
    Always encoded again, as Gen2's widget does, so no EXIF or XMP (GPS, camera, dates) goes with it:
    the Gen2 photo is sent to other systems through DCI. The original keeps them, in the archive."""
    from PIL import Image, ImageOps

    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:  # noqa: BLE001  (unreadable, unsupported format, decompression bomb ...)
        return None
    icc = img.info.get("icc_profile")  # the colours, not personal data: kept
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):  # JPEG has no transparency: flatten onto white
        img = img.convert("RGBA")
        flat = Image.new("RGB", img.size, "white")
        flat.paste(img, mask=img.getchannel("A"))
        img = flat
    elif img.mode != "RGB":
        img = img.convert("RGB")
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    while True:
        for q in QUALITIES:
            out = io.BytesIO()
            img.save(out, "JPEG", quality=q, optimize=True, **({"icc_profile": icc} if icc else {}))
            if out.tell() <= MAX_BYTES:
                return out.getvalue(), *img.size
        img = img.resize((max(1, int(img.width * 0.85)), max(1, int(img.height * 0.85))), Image.LANCZOS)
