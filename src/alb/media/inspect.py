"""Magic + bounded geometry. No decode, no render."""
import re
import struct

MAX_BYTES = 10 * 1024 * 1024
# Telegram lets a bot download files up to 20 MB, so a larger document could
# never arrive anyway. Photos keep their own, smaller limit above.
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_EDGE_SUM = 10000
MAX_RATIO = 20
MAX_CAPTION = 1024

JPEG = "image/jpeg"
PNG = "image/png"
WEBP = "image/webp"
PDF = "application/pdf"

_TYPES = {
    b"\xff\xd8\xff": JPEG,
    b"\x89PNG\r\n\x1a\n": PNG,
}


class MediaError(Exception):
    """Preflight or inbound inspection refused. Message is redacted."""


class DocumentTooLarge(MediaError):
    """A document over MAX_DOCUMENT_BYTES, by its declared size or its bytes."""


def detect(data):
    if not data:
        raise MediaError("empty image")
    if len(data) > MAX_BYTES:
        raise MediaError("image too large")
    media_type = _image_type(data)
    if media_type is None:
        raise MediaError("unsupported image type")
    return media_type


def _image_type(data):
    """The image type the first bytes say, with no size limit, or None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if data[:3] == b"\xff\xd8\xff":
        return JPEG
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return WEBP
    return None


def dimensions(data, media_type):
    if media_type == PNG:
        return _png_size(data)
    if media_type == JPEG:
        return _jpeg_size(data)
    if media_type == WEBP:
        return _webp_size(data)
    raise MediaError("unsupported image type")


def preflight(data, caption=""):
    """Outbound checks. No claim/quota on failure."""
    if caption is None:
        caption = ""
    if not isinstance(caption, str):
        raise MediaError("caption refused")
    if len(caption) > MAX_CAPTION:
        raise MediaError("caption too long")
    media_type = detect(data)
    width, height = dimensions(data, media_type)
    if width <= 0 or height <= 0:
        raise MediaError("image geometry refused")
    if width + height > MAX_EDGE_SUM:
        raise MediaError("image geometry refused")
    ratio = max(width, height) / min(width, height)
    if ratio > MAX_RATIO:
        raise MediaError("image geometry refused")
    return media_type, width, height


def display_name(media_type):
    return {JPEG: "image.jpg", PNG: "image.png", WEBP: "image.webp"}[media_type]


def detect_document(data):
    """What a document is, from its first bytes alone. Never its name or the
    type the sender's app claimed: both are the sender's words.

    A PDF, or an image sent as a file. Anything else is refused, including
    Office files and archives, which are ZIP inside and can hold anything.
    Nothing here opens, parses or renders the file.
    """
    if not data:
        raise MediaError("empty document")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise DocumentTooLarge("document too large")
    if data.startswith(b"%PDF-"):
        return PDF
    # Not detect(): its 10 MB photo limit would refuse an image file the
    # document limit allows, as the wrong type.
    media_type = _image_type(data)
    if media_type is None:
        raise MediaError("unsupported document type")
    return media_type


_EXTENSIONS = {PDF: (".pdf",), JPEG: (".jpg", ".jpeg"), PNG: (".png",), WEBP: (".webp",)}
_PLAIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._()-]{0,99}")


def document_name(name, media_type):
    """The sender's file name if it is plain and matches the bytes, else a
    generic one. It is only ever shown in the letter; it never becomes a path.

    Plain: starts with a letter or digit, at most 100 characters of letters,
    digits, space and . _ - ( ), no "..", and ending in the extension of the
    type the bytes are.
    """
    extensions = _EXTENSIONS[media_type]
    if (isinstance(name, str) and _PLAIN_NAME.fullmatch(name) and ".." not in name
            and name.lower().endswith(extensions)):
        return name
    return "document" + extensions[0]


def _png_size(data):
    if len(data) < 24:
        raise MediaError("image truncated")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _jpeg_size(data):
    i = 2
    n = len(data)
    while i + 9 <= n:
        if data[i] != 0xFF:
            raise MediaError("image truncated")
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            height = int.from_bytes(data[i + 5:i + 7], "big")
            width = int.from_bytes(data[i + 7:i + 9], "big")
            return width, height
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            i += 2
            continue
        if i + 4 > n:
            break
        seglen = int.from_bytes(data[i + 2:i + 4], "big")
        if seglen < 2:
            raise MediaError("image truncated")
        i += 2 + seglen
    raise MediaError("image truncated")


def _webp_size(data):
    if len(data) < 30:
        raise MediaError("image truncated")
    chunk = data[12:16]
    if chunk == b"VP8X":
        w = 1 + int.from_bytes(data[24:27], "little")
        h = 1 + int.from_bytes(data[27:30], "little")
        return w, h
    if chunk == b"VP8 ":
        # lossy: 3-byte frame tag, then 0x9d 0x01 0x2a, then 16-bit w/h
        i = 20
        if data[i:i + 3] != b"\x9d\x01\x2a":
            i = data.find(b"\x9d\x01\x2a")
            if i < 0 or i + 7 > len(data):
                raise MediaError("image truncated")
        else:
            i = 20
        w = int.from_bytes(data[i + 3:i + 5], "little") & 0x3FFF
        h = int.from_bytes(data[i + 5:i + 7], "little") & 0x3FFF
        return w, h
    if chunk == b"VP8L":
        bits = int.from_bytes(data[21:25], "little")
        w = (bits & 0x3FFF) + 1
        h = ((bits >> 14) & 0x3FFF) + 1
        return w, h
    raise MediaError("image truncated")
