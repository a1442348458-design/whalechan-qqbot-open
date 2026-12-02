"""Create one deterministic deployment ZIP for Windows and Linux."""
import argparse
import hashlib
from pathlib import Path
import re
import stat
import zipfile

RELEASE_DIR = Path(__file__).resolve().parent
FILES = (
    ".env.example", "ACCEPTANCE.md", "README.md", "compose.yaml", "compose.ops.yaml",
    "compose.plugins.yaml", "maintenance.py", "start.cmd", "start.ps1", "start.sh",
)
VERSION_PATTERN = r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9][A-Za-z0-9.-]*)?"


def image_ref(value: str | None, service: str, version: str) -> str:
    if value is None:
        return f"whalechan-{service}:{version}"
    if not re.fullmatch(r"[a-z0-9][a-z0-9._:/-]*", value, re.ASCII | re.IGNORECASE):
        raise ValueError(f"Invalid {service} image reference.")
    if not value.endswith(f":{version}"):
        raise ValueError(f"The {service} image tag must match release version {version}.")
    return value


def package(version: str, output: Path, backend: str | None, web: str | None) -> Path:
    if not re.fullmatch(VERSION_PATTERN, version):
        raise ValueError("Use a version such as 3.0.0 or 3.0.0-rc.1.")
    refs = {"WHALECHAN_BACKEND_IMAGE": image_ref(backend, "backend", version),
            "WHALECHAN_WEB_IMAGE": image_ref(web, "web", version)}
    prefix = f"whalechan-{version}"
    output.mkdir(parents=True, exist_ok=True)
    archive_path = output / f"{prefix}.zip"
    contents = {
        name: (RELEASE_DIR / name).read_bytes().replace(b"\r\n", b"\n") for name in FILES
    }
    template = contents[".env.example"].decode("utf-8")
    template = "\n".join(
        f"{name}={refs[name]}" if (name := line.partition("=")[0]) in refs else line
        for line in template.splitlines()
    )
    contents[".env.example"] = (template + "\n").encode("utf-8")

    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in sorted(contents.items()):
            if name == "start.cmd":
                content = content.replace(b"\n", b"\r\n")
            entry = zipfile.ZipInfo(f"{prefix}/{name}")
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | (0o755 if name == "start.sh" else 0o644)) << 16
            archive.writestr(entry, content, compress_type=zipfile.ZIP_DEFLATED)

    with archive_path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    archive_path.with_suffix(".zip.sha256").write_text(
        f"{digest}  {archive_path.name}\n", encoding="ascii", newline="\n"
    )
    return archive_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", type=Path, default=RELEASE_DIR / "dist")
    parser.add_argument("--backend-image")
    parser.add_argument("--web-image")
    args = parser.parse_args()
    if (args.backend_image is None) != (args.web_image is None):
        parser.error("Provide both registry image references or omit both for local image tags.")
    try:
        path = package(args.version, args.output, args.backend_image, args.web_image)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(path.resolve())


if __name__ == "__main__":
    main()
