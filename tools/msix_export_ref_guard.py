"""Restrict the Focus MSIX export to its one isolated builder branch and push event."""
from __future__ import annotations

import os
import re
import sys

_ALLOWED_BRANCH = "codex/focus-source-pinned-msix-export-20261201-0333"
_ALLOWED_REF = re.compile(r"refs/heads/codex/[A-Za-z0-9][A-Za-z0-9._/-]*\\Z", re.ASCII)


def validate_export_context(event: str, ref: str, ref_type: str) -> str:
    """Return the exact approved builder branch, or fail closed."""
    if event != "push":
        raise ValueError("Focus MSIX export requires an explicit request-marker push")
    if ref_type != "branch" or not isinstance(ref, str) or not _ALLOWED_REF.fullmatch(ref):
        raise ValueError("MSIX export requires refs/heads/codex/*")
    branch = ref.removeprefix("refs/heads/")
    parts = branch.split("/")
    if any(part in ("", ".", "..") or part.startswith(".") or part.endswith(".")
           for part in parts):
        raise ValueError("invalid work branch components")
    if branch != _ALLOWED_BRANCH:
        raise ValueError("MSIX export requires the exact pinned Focus builder branch")
    return branch


def main() -> int:
    try:
        branch = validate_export_context(
            os.environ.get("GITHUB_EVENT_NAME", ""),
            os.environ.get("GITHUB_REF", ""),
            os.environ.get("GITHUB_REF_TYPE", ""),
        )
    except ValueError as exc:
        print("MSIX_EXPORT_HOLD: " + str(exc), file=sys.stderr)
        return 2
    print("MSIX_EXPORT_BRANCH_OK: " + branch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
