"""Build a reproducible, single-file Python executable from the runtime modules."""
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def build(target):
    with ZipFile(target, "w", compression=ZIP_STORED) as archive:
        archive.writestr(ZipInfo("__main__.py"), "from release_check import main\nraise SystemExit(main())\n")
        for name in ("release_check.py", "release_lab.py", "release_report.py", "LICENSE"):
            archive.writestr(ZipInfo(name), (ROOT / name).read_bytes())


if __name__ == "__main__":
    dest = ROOT / "dist" / "release-check.pyz"
    dest.parent.mkdir(exist_ok=True)
    build(dest)
    print(dest)
