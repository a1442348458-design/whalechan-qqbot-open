"""Offline backup and restore for the release Compose volumes."""
import argparse
import hashlib
import json
import os
import re
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

VOLUMES = ("app_data", "uploads", "redis_data")
ARTIFACTS = ("instance.env", *(f"{name}.tar" for name in VOLUMES))
FORMAT_VERSION = 1


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_member(member: tarfile.TarInfo) -> tarfile.TarInfo:
    path = PurePosixPath(member.name)
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in member.name
        or not (member.isfile() or member.isdir())
        or (path == PurePosixPath(".") and not member.isdir())
    ):
        raise ValueError(f"Unsupported archive member: {member.name!r}")
    return member


def restore_member(member: tarfile.TarInfo, destination: str) -> tarfile.TarInfo:
    check_member(member)
    safe = tarfile.data_filter(member, destination)
    return safe.replace(uid=member.uid, gid=member.gid)


def backup(target: Path, volume_root: Path, config: Path) -> None:
    if target.exists():
        raise FileExistsError(f"Backup already exists: {target.name}")
    with tempfile.TemporaryDirectory(prefix=".partial-", dir=target.parent) as directory:
        staging = Path(directory) / target.name
        staging.mkdir(mode=0o700)
        shutil.copyfile(config, staging / "instance.env")
        for name in VOLUMES:
            with tarfile.open(staging / f"{name}.tar", "w") as archive:
                archive.add(volume_root / name, arcname=".", filter=check_member)
        manifest = {"version": FORMAT_VERSION, "sha256": {name: digest(staging / name) for name in ARTIFACTS}}
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        owner = target.parent.stat()
        for item in staging.iterdir():
            item.chmod(0o600)
            if hasattr(os, "chown") and os.geteuid() == 0:
                os.chown(item, owner.st_uid, owner.st_gid)
        if hasattr(os, "chown") and os.geteuid() == 0:
            os.chown(staging, owner.st_uid, owner.st_gid)
        # Serialize publication of the same snapshot name.
        lock = target.with_name(f".lock-{target.name}")
        lock.mkdir(mode=0o700)
        try:
            if target.exists():
                raise FileExistsError(f"Backup already exists: {target.name}")
            staging.rename(target)
        finally:
            lock.rmdir()


def verify(source: Path) -> None:
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    expected = manifest.get("sha256", {})
    if manifest.get("version") != FORMAT_VERSION or set(expected) != set(ARTIFACTS):
        raise ValueError("Unsupported or incomplete backup manifest")
    for name in ARTIFACTS:
        if digest(source / name) != expected[name]:
            raise ValueError(f"Backup checksum mismatch: {name}")
    for name in VOLUMES:
        with tarfile.open(source / f"{name}.tar", "r:") as archive:
            for member in archive:
                check_member(member)


def restore(source: Path, volume_root: Path, config: Path) -> None:
    verify(source)
    if digest(config) != digest(source / "instance.env"):
        raise ValueError("Restore instance.env as the new project's .env before restoring volumes.")
    for name in VOLUMES:
        if any((volume_root / name).iterdir()):
            raise ValueError(f"Restore requires empty volumes. Volume {name} is not empty.")
    for name in VOLUMES:
        with tarfile.open(source / f"{name}.tar", "r:") as archive:
            archive.extractall(volume_root / name, filter=restore_member, numeric_owner=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("backup", "verify", "restore"))
    parser.add_argument("snapshot", help="Name of a snapshot directory under backups")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", args.snapshot):
        parser.error("Snapshot name must be 1–64 letters, digits, underscores or hyphens.")
    snapshot = Path("/backups") / args.snapshot
    try:
        if args.operation == "verify":
            verify(snapshot)
        else:
            function = backup if args.operation == "backup" else restore
            function(snapshot, Path("/volumes"), Path("/instance.env"))
    except (OSError, ValueError, tarfile.TarError) as error:
        parser.exit(1, f"{error}\n")
    print(f"{args.operation} completed: {args.snapshot}")


if __name__ == "__main__":
    main()
