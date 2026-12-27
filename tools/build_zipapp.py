"""Build a reproducible, single-file Python executable from the runtime modules."""
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def build(target):
    with ZipFile(target, "w", compression=ZIP_STORED) as archive:
        archive.writestr(ZipInfo("__main__.py"), "from http_release_gate.cli import main\nraise SystemExit(main())\n")
        files = sorted((ROOT / "http_release_gate").glob("*.py"))
        for source in [ROOT / "LICENSE", *files]:
            archive.writestr(ZipInfo(source.relative_to(ROOT).as_posix()), source.read_bytes())


if __name__ == "__main__":
    dest = ROOT / "dist" / "release-check.pyz"
    dest.parent.mkdir(exist_ok=True)
    build(dest)
    print(dest)
