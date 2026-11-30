"""Pure raw-byte contract for GUI-generated File Integrity CSV exports."""

UTF8_BOM = b"\xef\xbb\xbf"


def assert_utf8_bom(raw: bytes) -> None:
    """Reject decoded text or CSV bytes that lost the required UTF-8 BOM."""
    if not isinstance(raw, bytes):
        raise AssertionError("CSV export must be read as raw bytes")
    if not raw.startswith(UTF8_BOM):
        raise AssertionError("CSV is missing UTF-8 BOM")
