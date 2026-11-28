"""Create MSIX transfer artifact for Windows-all-auto, never a Store submission."""
from __future__ import annotations
import argparse
from hashlib import sha1, sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_windows_msix import source_branch, source_head, verify_assets, verify_inputs
import xml.etree.ElementTree as ET
import zipfile

SLUG=re.compile(r"^[a-z][a-z0-9-]{3,39}$")
SHA40=re.compile(r"^[a-f0-9]{40}$")
OWNER="shihuiarenjinba-png"

def fail(reason):
    raise ValueError("FACTORY_HANDOFF_HOLD: "+reason)


def git_blob_sha(data: bytes) -> str:
    """Return the Git SHA-1 blob object ID for the exact byte sequence."""
    if not isinstance(data, bytes):
        fail("approved Identity artifact bytes missing")
    header = b"blob " + str(len(data)).encode("ascii") + b"\0"
    return sha1(header + data).hexdigest()


def parse_approved_identity_bytes(data: bytes) -> dict:
    if not isinstance(data, bytes) or not data:
        fail("APP approved Identity artifact bytes missing")
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        fail("APP approved Identity artifact is malformed")
    if not isinstance(value, dict):
        fail("APP approved Identity artifact is malformed")
    return value

def msix_data(path:Path)->dict:
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 300*1024*1024:
        fail("MSIX missing, symlinked or oversized")
    try:
        with zipfile.ZipFile(path) as z:
            entries=z.infolist()
            if not 1 <= len(entries) <= 2000:fail("unsafe MSIX file count")
            for entry in entries:
                name=entry.filename.replace("\\","/")
                if (name.startswith("/") or ".." in name.split("/") or
                    entry.file_size>300*1024*1024 or
                    (entry.compress_size and entry.file_size>100*entry.compress_size)):
                    fail("unsafe MSIX ZIP member")
            # A ZIP with an AppxManifest is not necessarily an MSIX. MakeAppx
            # always emits both the OPC content-types file and a block map.
            # Reject ambiguous case-insensitive names before looking up entries.
            names=[e.filename.replace("\\","/").lower() for e in entries]
            if len(set(names))!=len(names):
                fail("duplicate MSIX ZIP member names")
            required={"appxmanifest.xml","appxblockmap.xml","[content_types].xml"}
            if not required.issubset(names):
                fail("required MSIX package metadata missing")
            by_name=dict(zip(names,entries))
            for name in required:
                entry=by_name[name]
                if not 0<entry.file_size<=2*1024*1024:
                    fail("invalid MSIX package metadata size")
            root=ET.fromstring(z.read(by_name["appxmanifest.xml"]))
            blockmap=ET.fromstring(z.read(by_name["appxblockmap.xml"]))
            content_types=ET.fromstring(z.read(by_name["[content_types].xml"]))
            if root.tag.split("}")[-1]!="Package":
                fail("MSIX package manifest root invalid")
            if blockmap.tag.split("}")[-1]!="BlockMap":
                fail("MSIX block map root invalid")
            if content_types.tag.split("}")[-1]!="Types":
                fail("MSIX content types root invalid")
            # Metadata alone does not make a runnable Windows package. Bind the
            # manifest's sole application to a real, readable EXE ZIP member.
            applications=[e for e in root.iter()
                          if e.tag.rsplit("}",1)[-1]=="Application"]
            if len(applications)!=1:
                fail("MSIX must declare exactly one executable application")
            executable=applications[0].attrib.get("Executable")
            if not isinstance(executable,str):
                fail("MSIX executable path missing")
            exe_path=executable.replace("\\","/")
            components=exe_path.split("/")
            if (not exe_path.lower().endswith(".exe") or
                any(not part or part in (".","..") or
                    part.endswith((" ",".")) or ":" in part or
                    any(ord(ch)<32 or ord(ch)==127 for ch in part)
                    for part in components)):
                fail("unsafe MSIX executable path")
            payload=by_name.get(exe_path.casefold())
            if payload is None or payload.is_dir() or not 0<payload.file_size<=300*1024*1024:
                fail("manifest executable payload missing or empty")
            exe_digest=sha256()
            # Reading to EOF also validates the ZIP member's CRC before export.
            with z.open(payload) as executable_stream:
                for chunk in iter(lambda:executable_stream.read(1024*1024),b""):
                    exe_digest.update(chunk)
    except (zipfile.BadZipFile,ET.ParseError,KeyError,RuntimeError,OSError) as error:
        fail("invalid MSIX container: "+type(error).__name__)
    identity=next((x for x in root.iter() if x.tag=="Identity" or x.tag.endswith("}Identity")),None)
    if identity is None:fail("MSIX identity absent")
    fields={key:identity.attrib.get(key.title()) for key in ("name","publisher","version")}
    if not all(isinstance(v,str) and v for v in fields.values()):fail("MSIX identity fields incomplete")
    digest=sha256()
    with path.open("rb") as reader:
        for piece in iter(lambda:reader.read(1024*1024),b""):digest.update(piece)
    fields.update(package_sha256=digest.hexdigest(),package_bytes=path.stat().st_size,
                  executable_sha256=exe_digest.hexdigest())
    return fields


def validate_app_handoff(
    data: dict,
    approved: dict,
    source_sha: str,
    branch: str,
    actual: dict,
    approved_identity_bytes: bytes | None = None,
) -> None:
    """Fail closed unless the bundled Identity bytes and all APP intake fields match."""
    if not isinstance(data, dict) or not isinstance(approved, dict) or not isinstance(actual, dict):
        fail("APP handoff metadata or verified inputs are invalid")
    if approved.get("operator_verified") is not True:
        fail("APP approved Identity lacks operator_verified=true")
    parsed_identity = parse_approved_identity_bytes(approved_identity_bytes)
    if parsed_identity != approved:
        fail("APP approved Identity artifact differs from validated return")
    identity_blob_sha = git_blob_sha(approved_identity_bytes)
    if data.get("approved_identity_file_sha") != identity_blob_sha:
        fail("APP approved Identity artifact bytes/hash mismatch")

    expected = {
        "schema_version": 1,
        "source_repository": "https://github.com/" + OWNER + "/AI-App-Factory",
        "source_sha": source_sha,
        "type": "app",
        "package": "package.msix",
        "status": "QA_UNSIGNED",
        "expected_head_sha": source_sha,
        "factory_head_sha": source_sha,
        "product_type": "APP",
        "source_factory": "AI-App-Factory",
        "source_branch": branch,
        "request_id": approved.get("request_id"),
        "store_id": approved.get("store_id"),
        "display_name": approved.get("display_name"),
        "prebuilt_exe_sha256": actual.get("executable_sha256"),
        "package_sha256": actual.get("package_sha256"),
        "package_bytes": actual.get("package_bytes"),
        "package_version_gate": approved.get("package_version_gate"),
        "approved_identity_file_sha": identity_blob_sha,
        "identity": {key: actual[key] for key in ("name", "publisher", "version")},
    }
    for field, value in expected.items():
        if value is None or data.get(field) != value:
            fail("APP handoff field missing or mismatched: " + field)
    if not isinstance(data.get("prebuilt_exe_sha256"), str) or not re.fullmatch(
        r"[0-9a-f]{64}", data["prebuilt_exe_sha256"]
    ):
        fail("APP handoff executable SHA-256 is invalid")
def create_handoff(repo_root: Path, slug: str, package: Path, output: Path, source_sha: str) -> dict:
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        fail("invalid product slug")
    if not SHA40.fullmatch(str(source_sha)):
        fail("invalid Git source commit")
    repo_root = Path(repo_root).resolve(strict=True)
    try:
        actual_head = source_head(repo_root)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        fail("source checkout unavailable: " + str(error)[:120])
    if actual_head != source_sha:
        fail("Git source SHA does not match current HEAD")

    config_path = repo_root / "factory/config.json"
    if config_path.is_symlink() or not config_path.is_file():
        fail("factory configuration missing or linked")
    config_diff = subprocess.run(
        ["git", "-C", str(repo_root), "diff", "--quiet", "HEAD", "--", "factory/config.json"],
        check=False,
        capture_output=True,
        timeout=20,
    )
    if config_diff.returncode != 0:
        fail("Factory config differs from committed source HEAD")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    kind = config.get("kind")
    if kind not in ("app", "game"):
        fail("Factory app/game kind missing")

    manifest_path = repo_root / "products" / slug / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        fail("product manifest missing or linked")
    app_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if app_manifest.get("slug") != slug or app_manifest.get("kind") != kind:
        fail("product manifest / factory mismatch")

    expected_assets = None
    approved_identity_bytes = None
    if kind == "app":
        identity_path = repo_root / "products" / slug / "store" / "approved-identity.json"
        if identity_path.is_symlink() or not identity_path.is_file():
            fail("Identity missing: approved Identity return missing; do not invent")
        approved_identity_bytes = identity_path.read_bytes()
        approved_snapshot = parse_approved_identity_bytes(approved_identity_bytes)
        try:
            product, approved = verify_inputs(repo_root, slug)
            expected_assets = verify_assets(product)
        except (ValueError, OSError, KeyError) as error:
            fail(str(error)[:200])
        if approved_snapshot != approved:
            fail("approved Identity changed during validation")
    else:
        approved_path = repo_root / "products" / slug / "store/approved-identity.json"
        if approved_path.is_symlink() or not approved_path.is_file():
            fail("official Identity approval input missing")
        approved = json.loads(approved_path.read_text(encoding="utf-8"))
        if (
            approved.get("reviewed") is not True
            or approved.get("source") != "partner_center"
            or not isinstance(approved.get("store_id"), str)
            or not approved["store_id"].strip()
        ):
            fail("Partner Center approval not recorded")

    actual = msix_data(package)
    for field in ("name", "publisher", "version"):
        if approved.get(field) != actual[field]:
            fail("MSIX identity differs from approved " + field)

    if expected_assets is not None:
        try:
            with zipfile.ZipFile(package) as archive:
                members = {entry.filename.replace("\\", "/") for entry in archive.infolist()}
                for filename, expected_sha in expected_assets.items():
                    member = "Assets/" + filename
                    if member not in members:
                        fail("MSIX Store asset missing: " + filename)
                    actual_sha = sha256(archive.read(member)).hexdigest()
                    if actual_sha != expected_sha:
                        fail("MSIX Store asset differs from current source: " + filename)
        except (zipfile.BadZipFile, KeyError, OSError) as error:
            fail("invalid MSIX Store assets: " + type(error).__name__)

    basename = "AI-App-Factory" if kind == "app" else "AI-Game-Factory"
    result = {
        "schema_version": 1,
        "source_repository": "https://github.com/" + OWNER + "/" + basename,
        "source_sha": source_sha,
        "type": kind,
        "slug": slug,
        "package": "package.msix",
        "status": "QA_UNSIGNED",
        "package_sha256": actual["package_sha256"],
        "package_bytes": actual["package_bytes"],
        "executable_sha256": actual["executable_sha256"],
        "identity": {key: actual[key] for key in ("name", "publisher", "version")},
    }
    if expected_assets is not None:
        result["asset_sha256"] = expected_assets
    if kind == "app":
        branch = source_branch(repo_root)
        result.update({
            "product_type": "APP",
            "source_factory": "AI-App-Factory",
            "source_branch": branch,
            "expected_head_sha": source_sha,
            "factory_head_sha": source_sha,
            "request_id": approved["request_id"],
            "store_id": approved["store_id"],
            "display_name": approved["display_name"],
            "prebuilt_exe_sha256": actual["executable_sha256"],
            "package_version_gate": approved["package_version_gate"],
            "approved_identity_file_sha": git_blob_sha(approved_identity_bytes),
        })
        validate_app_handoff(
            result, approved, source_sha, branch, actual, approved_identity_bytes
        )

    dest = output / "factory-msix-handoff"
    if dest.exists():
        fail("output artifact already exists")
    dest.mkdir(parents=True)
    try:
        shutil.copyfile(package, dest / "package.msix")
        if kind == "app":
            identity_destination = dest / "approved-identity.json"
            identity_destination.write_bytes(approved_identity_bytes)
            bundled_identity_bytes = identity_destination.read_bytes()
            if bundled_identity_bytes != approved_identity_bytes:
                fail("bundled approved Identity bytes differ from validated return")
            validate_app_handoff(
                result, approved, source_sha, branch, actual, bundled_identity_bytes
            )
        if msix_data(dest / "package.msix")["package_sha256"] != actual["package_sha256"]:
            fail("copied MSIX hash mismatch")
        (dest / "handoff.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return result
def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("--slug",required=True)
    parser.add_argument("--msix",required=True,type=Path)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--repository-root",type=Path,default=Path(__file__).resolve().parents[1])
    args=parser.parse_args(argv)
    try:
        head=subprocess.check_output(["git","rev-parse","HEAD"],
            cwd=args.repository_root,encoding="utf-8",timeout=8).strip()
        print(json.dumps(create_handoff(args.repository_root,args.slug,args.msix,
            args.output,head),ensure_ascii=False))
        return 0
    except (OSError,ValueError,subprocess.CalledProcessError,subprocess.TimeoutExpired,KeyError) as exc:
        print("HOLD:",type(exc).__name__,str(exc)[:160],file=sys.stderr)
        return 2

if __name__=="__main__":raise SystemExit(main())
