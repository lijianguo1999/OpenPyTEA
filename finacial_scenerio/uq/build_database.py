"""Build in staging, validate and only then publish snapshots."""
from pathlib import Path
import argparse, sys, tempfile

HOME = Path(__file__).resolve().parent
sys.path.insert(0, str(HOME / "src"))
from economic_uq.database import build, inputs
from economic_uq.excel import export, verify


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--sqlite-only",
        action="store_true",
        help="Skip Excel and previews",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=HOME) as folder:
        root = Path(folder)
        for name in ["database", "calibration", "reports"]:
            (root / name).mkdir()
        meta = build(root)
        if not args.sqlite_only:
            export(root)
            verify(root)
        if inputs() != meta["files"]:
            raise RuntimeError("Input hash mismatch")
        for path in root.glob("*/*"):
            dst = HOME / path.relative_to(root)
            dst.parent.mkdir(exist_ok=True)
            if path.suffix != ".png":
                path.replace(dst)
        print(
            meta["database_sha256"],
            meta["prices"],
            meta["status"],
        )


if __name__ == "__main__":
    main()
