"""Create the three research exports with the local artifact-tool runtime."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "outputs/scenario-uq/D01"


def export(runtime, tools):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "node_modules").symlink_to(
            runtime / "node/node_modules",
            target_is_directory=True,
        )
        shutil.copy(HERE / "export.mjs", work)
        subprocess.run(
            [runtime / "node/bin/node", "export.mjs", OUT],
            cwd=work,
            check=True,
        )
        for book in json.loads(
            (work / "tables.json").read_text()
        ):
            filename = book["file"] + ".xlsx"
            args = ["--middle"]
            checks = []
            for sheet in book["checks"]:
                name = sheet["name"]
                last = sheet["last"]
                args.extend(["--print-output", name])
                checks.extend(
                    [
                        "--title",
                        f"{name}!B2:{last}2",
                        "--gutter",
                        f"{name}!A",
                        "--neutral-header",
                        f"{name}!B6:{last}6",
                    ]
                )
            for cmd, options in [
                ("set_default_font", args),
                ("check_style", args + checks),
                ("check_formulas", []),
            ]:
                subprocess.run(
                    [
                        runtime / "python/bin/python",
                        tools / (cmd + ".py"),
                        work / filename,
                        *options,
                    ],
                    check=True,
                )
            shutil.copy(work / filename, OUT / filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--runtime",
        type=Path,
        default=Path.home()
        / ".cache/codex-runtimes/codex-primary-runtime/dependencies",
    )
    parser.add_argument(
        "--tools",
        type=Path,
        help="Spreadsheet skill container_tools directory",
    )
    args = parser.parse_args()
    if not args.tools:
        args.tools = sorted(
            (
                Path.home()
                / ".codex/plugins/cache/openai-primary-runtime/spreadsheets"
            ).glob("*/skills/spreadsheets/container_tools")
        )[-1]
    export(args.runtime, args.tools)
