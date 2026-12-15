"""Step 1 of the migration plan (Phase 1, section H): preserve the originals.

The source folder is copied file by file into a new archive folder, each copy is
marked read-only, and a SHA-256 manifest is written. Every migration step reads
only from the archive. The source folder is opened for reading only and never
changed. Excel lock files (~$...) are skipped.
"""

import hashlib
import json
import os
import shutil
import stat
from datetime import datetime
from pathlib import Path

MANIFEST = "MANIFEST.json"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def create_archive(source: Path, archive_root: Path) -> Path:
    source, archive_root = source.resolve(), archive_root.resolve()
    if not source.is_dir():
        raise ValueError(f"Source folder not found: {source}")
    if archive_root == source or source in archive_root.parents:
        raise ValueError("The archive must be outside the source folder.")
    target = archive_root / f"excel-archive-{datetime.now():%Y%m%d-%H%M%S}"
    target.mkdir(parents=True, exist_ok=False)
    files = []
    for path in sorted(source.rglob("*.xlsx")):
        if path.name.startswith("~$"):
            continue
        rel = path.relative_to(source)
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        digest = sha256(dest)
        if digest != sha256(path):
            raise OSError(f"Copy of {rel} does not match the original.")
        os.chmod(dest, stat.S_IREAD)
        files.append({"path": rel.as_posix(), "sha256": digest, "bytes": dest.stat().st_size})
    manifest = {
        "created": datetime.now().isoformat(timespec="seconds"),
        "source": str(source),
        "files": files,
    }
    (target / MANIFEST).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.chmod(target / MANIFEST, stat.S_IREAD)
    return target


def verify_archive(archive: Path) -> list[str]:
    """Return a list of problems (empty = every file matches the manifest)."""
    manifest = json.loads((archive / MANIFEST).read_text(encoding="utf-8"))
    problems = []
    for f in manifest["files"]:
        p = archive / f["path"]
        if not p.exists():
            problems.append(f"missing: {f['path']}")
        elif sha256(p) != f["sha256"]:
            problems.append(f"changed: {f['path']}")
    return problems
