"""Validate the explicit, source-bound operator marker for one unsigned Focus MSIX build."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import stat
import sys

EXPECTED_PATH = Path("ops/focus-session-desk-msix-export.request.json")
SHA40 = re.compile(r"^[0-9a-f]{40}$")
REQUEST_ID = "app-focus-session-desk-b6b69464a9c7"
SOURCE_SHA = "b6b69464a9c7450489338bc7542fd22cf190ed42"
EXPECTED_FIELDS = {
    "schema_version",
    "source_sha",
    "request_id",
    "scope",
    "operator_confirmed",
}


class DuplicateRequestMarkerKey(ValueError):
    pass


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateRequestMarkerKey("duplicate request marker key")
        result[key] = value
    return result


def validate_request(path: Path, expected_source_sha: str, expected_request_id: str) -> dict:
    path = Path(path)
    if path != EXPECTED_PATH:
        raise ValueError("unexpected request marker path")
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError("request marker is linked")
    try:
        info = path.lstat()
    except FileNotFoundError as error:
        raise ValueError("explicit operator request marker is missing") from error
    if not stat.S_ISREG(info.st_mode) or info.st_size <= 0 or info.st_size > 4096:
        raise ValueError("request marker is not a bounded regular file")
    raw = path.read_bytes()
    if len(raw) != info.st_size or len(raw) > 4096:
        raise ValueError("request marker changed while reading")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except DuplicateRequestMarkerKey as error:
        raise ValueError("duplicate request marker key") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("request marker JSON is invalid") from error
    if not isinstance(data, dict) or set(data) != EXPECTED_FIELDS:
        raise ValueError("request marker fields are not exact")
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("request marker schema is invalid")
    if not SHA40.fullmatch(expected_source_sha) or expected_source_sha != SOURCE_SHA:
        raise ValueError("workflow source pin is invalid")
    if expected_request_id != REQUEST_ID:
        raise ValueError("workflow request pin is invalid")
    if data.get("source_sha") != expected_source_sha:
        raise ValueError("request marker source SHA mismatch")
    if data.get("request_id") != expected_request_id:
        raise ValueError("request marker request ID mismatch")
    if data.get("scope") != "UNSIGNED_QA_MSIX_ONLY":
        raise ValueError("request marker scope is not unsigned QA MSIX only")
    if data.get("operator_confirmed") is not True:
        raise ValueError("operator confirmation is required")
    return data


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--request-id", required=True)
    args = parser.parse_args(argv)
    try:
        validate_request(args.request, args.source_sha, args.request_id)
    except (OSError, ValueError) as error:
        print("MSIX_EXPORT_REQUEST_HOLD: " + str(error), file=sys.stderr)
        return 2
    print("MSIX_EXPORT_REQUEST_OK: " + args.source_sha + " " + args.request_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
