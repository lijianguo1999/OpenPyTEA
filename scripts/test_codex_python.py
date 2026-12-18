#!/usr/bin/env python3
"""Test Codex CLI or extract an OpenPyTEA project from selectable PDF text.

By default, this performs one small Codex request in a temporary directory
using the local Codex configuration. It does not print credentials or raw
Codex event payloads. Use --check-only to inspect local setup without making
an API request. With --extract-paper, use --preview-prompt to print the
complete prompt (including the paper text) offline.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


MARKER = "CODEX_PYTHON_CALL_OK"
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_PROMPT = SCRIPT_DIR / "prompts" / "paper_to_project.md"
DEFAULT_TEMPLATE = SCRIPT_DIR.parent / "examples/input_configs/case_study_1/project.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--codex",
        default=os.environ.get("CODEX_BIN") or shutil.which("codex"),
        help="Codex CLI executable (default: CODEX_BIN or PATH lookup)",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Check executable and config paths without sending a model request",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        help="Maximum seconds for Codex (default: unlimited for PDF extraction, 120 otherwise)",
    )
    parser.add_argument(
        "--codex-home",
        default=os.environ.get("CODEX_HOME"),
        help="Optional Codex config directory to pass to the child process",
    )
    parser.add_argument(
        "--extract-paper",
        type=Path,
        help="Extract complete-route cases from a PDF into a template-shaped project.json",
    )
    parser.add_argument(
        "--template",
        type=Path,
        default=DEFAULT_TEMPLATE,
        help="OpenPyTEA project.json template (default: case_study_1 template)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Extraction output directory (default: <paper directory>/codex_extraction)",
    )
    parser.add_argument("--prompt-file", type=Path, default=DEFAULT_PROMPT,
                        help="UTF-8 extraction prompt (default: scripts/prompts/paper_to_project.md)")
    parser.add_argument("--preview-prompt", action="store_true",
                        help="Print the rendered extraction prompt without starting Codex")
    args = parser.parse_args()
    if args.preview_prompt and not args.extract_paper:
        parser.error("--preview-prompt requires --extract-paper")
    if args.check_only and args.extract_paper:
        parser.error("--check-only cannot be combined with --extract-paper")
    if args.timeout is None and not args.extract_paper:
        args.timeout = 120
    return args


def build_prompt(path: Path, pdf_name: str, template: dict, paper_text: str) -> str:
    """Replace placeholders once, leaving braces inside JSON and PDF text intact."""
    source = path.expanduser().read_text(encoding="utf-8")
    values = {
        "pdf_name": pdf_name,
        "template_json": json.dumps(template, ensure_ascii=False, indent=2),
        "paper_text": paper_text,
    }
    token = re.compile(r"\{\{(\w+)\}\}")
    names = token.findall(source)
    if sorted(names) != sorted(values):
        raise ValueError(
            "Use {{pdf_name}}, {{template_json}} and {{paper_text}} exactly once each."
        )
    return token.sub(lambda match: values[match[1]], source)


def run() -> int:
    args = parse_args()
    if args.preview_prompt:
        return extract_paper(args)
    if not args.codex:
        print("FAIL: codex executable was not found. Set CODEX_BIN or pass --codex.")
        return 2

    executable = Path(args.codex).expanduser()
    if executable.is_absolute() and not executable.is_file():
        print(f"FAIL: Codex executable does not exist: {executable}")
        return 2

    codex_home = Path(args.codex_home).expanduser() if args.codex_home else Path.home() / ".codex"
    print(f"Python: {sys.executable}")
    print(f"Codex CLI: {args.codex}")
    print(f"HOME: {Path.home()}")
    print(f"CODEX_HOME: {codex_home} ({'exists' if codex_home.is_dir() else 'not found'})")

    try:
        version = subprocess.run(
            [args.codex, "--version"],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
            env=_child_env(args.codex_home),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"FAIL: Could not run Codex CLI ({type(exc).__name__}).")
        return 2
    print(f"Version: {version.stdout.strip() or 'available'}")

    if args.extract_paper:
        return extract_paper(args)

    if args.check_only:
        print("PASS: Python can locate and run Codex CLI. Authentication was not tested.")
        return 0

    prompt = (
        "This is a connectivity test. "
        f"Reply with exactly {MARKER}"
    )
    with tempfile.TemporaryDirectory(prefix="openpytea-codex-test-") as temp_dir:
        final_path = Path(temp_dir) / "final.txt"
        command = [
            args.codex,
            "exec",
            "--json",
            "--cd",
            temp_dir,
            "--skip-git-repo-check",
            "--output-last-message",
            str(final_path),
            "-",
        ]
        try:
            result = subprocess.run(
                command,
                input=prompt,
                capture_output=True,
                text=True,
                timeout=args.timeout,
                env=_child_env(args.codex_home),
            )
        except subprocess.TimeoutExpired:
            print(f"FAIL: Codex did not finish within {args.timeout} seconds.")
            return 1
        except OSError as exc:
            print(f"FAIL: Could not start Codex ({type(exc).__name__}).")
            return 2

        event_types: set[str] = set()
        malformed_lines = 0
        for line in result.stdout.splitlines():
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                malformed_lines += 1
                continue
            if isinstance(event, dict) and isinstance(event.get("type"), str):
                event_types.add(event["type"])

        print(f"Exit code: {result.returncode}")
        print(f"JSONL event types: {', '.join(sorted(event_types)) or '(none)'}")
        if malformed_lines:
            print(f"Non-JSON stdout lines: {malformed_lines}")

        final_text = final_path.read_text(encoding="utf-8").strip() if final_path.exists() else ""
        if result.returncode == 0 and MARKER in final_text:
            print("PASS: Python successfully invoked Codex, received JSONL events, and got the expected response.")
            return 0

        # Avoid echoing raw stderr or model output because either can contain
        # account or request details. Give only actionable, bounded diagnostics.
        if result.returncode != 0:
            print("FAIL: Codex returned a non-zero exit code. Raw stderr was withheld to avoid exposing credentials.")
            if result.stderr.strip():
                print("Inspect the Codex CLI configuration and authentication in this same process environment.")
        else:
            print("FAIL: Codex exited successfully but the expected response marker was not found.")
        return 1


def _child_env(codex_home: str | None) -> dict[str, str]:
    env = os.environ.copy()
    if codex_home:
        env["CODEX_HOME"] = str(Path(codex_home).expanduser())
    return env


def _read_pdf_text(pdf_path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF extraction requires pypdf. Install it with `python -m pip install pypdf`.") from exc
    reader = PdfReader(str(pdf_path))
    pages = []
    for page_number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(f"[PAGE {page_number}]\n{text}")
    paper_text = "\n\n".join(pages)
    return paper_text


def _shape_issues(project: object, template: dict) -> list[str]:
    """Check the generated JSON against the OpenPyTEA multi-plant template shape."""
    issues: list[str] = []
    if not isinstance(project, dict):
        return ["The generated JSON root is not an object."]
    expected_root = set(template)
    if set(project) != expected_root:
        issues.append(f"Top-level keys must be exactly {sorted(expected_root)}.")
    for key in ("project", "analysis", "output"):
        if not isinstance(project.get(key), dict):
            issues.append(f"'{key}' must be an object.")
        elif key in template and set(project[key]) != set(template[key]):
            issues.append(f"'{key}' keys must match the template exactly.")
    plants = project.get("plants")
    if not isinstance(plants, list) or not plants:
        issues.append("'plants' must be a non-empty array.")
    else:
        template_entry = template.get("plants", [{}])[0]
        for i, plant in enumerate(plants, start=1):
            if not isinstance(plant, dict) or set(plant) != set(template_entry):
                issues.append(f"Plant {i} must use the template entry keys {sorted(template_entry)}.")
                continue
            if not isinstance(plant.get("name"), str) or not plant["name"].strip():
                issues.append(f"Plant {i} needs a non-empty name.")
            if not isinstance(plant.get("equipment"), list):
                issues.append(f"Plant {i} equipment must be an array.")
            elif any(not isinstance(item, dict) for item in plant["equipment"]):
                issues.append(f"Plant {i} equipment entries must be objects.")
            if not isinstance(plant.get("plant"), dict):
                issues.append(f"Plant {i} plant configuration must be an object.")
            else:
                template_plant_shapes = [
                    set(entry.get("plant", {})) for entry in template.get("plants", [])
                    if isinstance(entry, dict) and isinstance(entry.get("plant"), dict)
                ]
                allowed_plant_keys = set.union(*template_plant_shapes) if template_plant_shapes else set()
                required_plant_keys = set.intersection(*template_plant_shapes) if template_plant_shapes else set()
                actual_plant_keys = set(plant["plant"])
                if not required_plant_keys.issubset(actual_plant_keys):
                    issues.append(f"Plant {i} is missing common template plant fields: {sorted(required_plant_keys - actual_plant_keys)}.")
                if not actual_plant_keys.issubset(allowed_plant_keys):
                    issues.append(f"Plant {i} has non-template plant fields: {sorted(actual_plant_keys - allowed_plant_keys)}.")
    if isinstance(project.get("active_plant"), bool) or not isinstance(project.get("active_plant"), int):
        issues.append("'active_plant' must be an integer index.")
    elif isinstance(plants, list) and plants and not 0 <= project["active_plant"] < len(plants):
        issues.append("'active_plant' must point to an existing plant.")
    return issues


def _draft_issues(project: dict, template: dict) -> list[str]:
    """Additional invariants of the general prompt, after basic shape validation."""
    issues = []
    names = [entry["name"] for entry in project["plants"]]
    if len(set(names)) != len(names):
        issues.append("Plant names must be unique.")
    for index, entry in enumerate(project["plants"]):
        cfg = entry["plant"]
        if entry["name"] != cfg["plant_name"]:
            issues.append(f"plants[{index}].name must match plant_name.")
        for key in ("plant_products", "variable_opex_inputs"):
            if not isinstance(cfg.get(key), dict):
                issues.append(f"plants[{index}].plant.{key} must be an object.")

    def check_analysis(actual, expected, path):
        if isinstance(expected, dict):
            if not isinstance(actual, dict) or actual.keys() != expected.keys():
                issues.append(f"{path} must have the template keys.")
                return
            for key, value in expected.items():
                check_analysis(actual[key], value, f"{path}.{key}")
        elif path.endswith(".run") or path == "analysis.additional_capex":
            if actual is not False:
                issues.append(f"{path} must be false.")
        elif path.endswith((".cases", ".plants")) and actual != []:
            issues.append(f"{path} must be empty.")

    check_analysis(project["analysis"], template["analysis"], "analysis")
    return issues


def extract_paper(args: argparse.Namespace) -> int:
    """Run a text-first paper extraction through Codex and validate its project JSON."""
    pdf_path = args.extract_paper.expanduser().resolve()
    template_path = args.template.expanduser().resolve()
    if not pdf_path.is_file():
        print(f"FAIL: PDF not found: {pdf_path}")
        return 2
    if not template_path.is_file():
        print(f"FAIL: project template not found: {template_path}")
        return 2
    output_dir = (args.output_dir.expanduser().resolve() if args.output_dir else
                  pdf_path.parent / "codex_extraction")

    try:
        paper_text = _read_pdf_text(pdf_path)
        template = json.loads(template_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, RuntimeError) as exc:
        print(f"FAIL: Could not prepare extraction input: {exc}")
        return 2
    if not isinstance(template, dict) or not isinstance(template.get("plants"), list) or not template["plants"]:
        print("FAIL: Template is not a multi-plant OpenPyTEA project.json.")
        return 2

    try:
        prompt = build_prompt(args.prompt_file, pdf_path.name, template, paper_text)
        if args.prompt_file.resolve() == DEFAULT_PROMPT.resolve():
            context = {"pdf": str(pdf_path), "repository": str(SCRIPT_DIR.parent), "python": sys.executable}
            prompt = json.dumps(context, ensure_ascii=False) + "\n" + prompt
    except (OSError, ValueError) as exc:
        print(f"FAIL: Invalid prompt file: {exc}", file=sys.stderr)
        return 2
    if args.preview_prompt:
        sys.stdout.write(prompt)
        return 0

    inputs = (pdf_path, template_path, args.prompt_file.expanduser())
    for name in ("project.json", "missing_inputs.md"):
        dest = output_dir / name
        if dest.is_symlink() or (dest.exists() and any(dest.samefile(src) for src in inputs)):
            print(f"FAIL: Refusing to overwrite input or symlink: {dest}")
            return 2


    with tempfile.TemporaryDirectory(prefix="openpytea-codex-paper-") as temp_dir:
        work_dir = Path(temp_dir)
        final_path = work_dir / "codex-final.txt"
        command = [
            args.codex,
            "exec",
            "--json",
            "--cd",
            str(work_dir),
            "--skip-git-repo-check",
            "--output-last-message",
            str(final_path),
            "-",
        ]
        print(f"Extracting {pdf_path.name} with {args.prompt_file.name}. "
              f"PDF text length: {len(paper_text):,} characters.", flush=True)
        try:
            result = subprocess.run(
                command,
                input=prompt,
                capture_output=True,
                text=True,
                timeout=args.timeout,
                env=_child_env(args.codex_home),
            )
        except subprocess.TimeoutExpired:
            print(f"FAIL: Extraction exceeded the {args.timeout}-second timeout.")
            return 1
        except OSError as exc:
            print(f"FAIL: Could not start Codex ({type(exc).__name__}).")
            return 2

        event_types: set[str] = set()
        for line in result.stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict) and isinstance(event.get("type"), str):
                event_types.add(event["type"])
        print(f"Codex exit code: {result.returncode}")
        print(f"JSONL event types: {', '.join(sorted(event_types)) or '(none)'}")
        if result.returncode != 0:
            print("FAIL: Codex extraction failed. Raw stderr was withheld to avoid exposing credentials.")
            return 1

        project_path = work_dir / "project.json"
        report_path = work_dir / "missing_inputs.md"
        if project_path.is_symlink() or report_path.is_symlink():
            print("FAIL: Expected regular output files.")
            return 1
        if not report_path.is_file() or not report_path.stat().st_size:
            print("FAIL: Missing or empty missing_inputs.md.")
            return 1
        if not project_path.is_file():
            output_dir.mkdir(parents=True, exist_ok=True)
            review_path = output_dir / "no_project.md"
            if review_path.exists() or review_path.is_symlink():
                print("FAIL: No project generated. Existing no_project.md left unchanged.")
                return 1
            shutil.copyfile(report_path, review_path)
            print(f"FAIL: No project generated. See {review_path}")
            return 1
        try:
            generated = json.loads(project_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"FAIL: Generated project.json is unreadable or invalid: {exc}")
            return 1
        issues = _shape_issues(generated, template)
        if not issues and args.prompt_file.expanduser().resolve() == DEFAULT_PROMPT:
            issues = _draft_issues(generated, template)
        if issues:
            print("FAIL: Generated JSON does not match the template structure:")
            for issue in issues:
                print(f"- {issue}")
            return 1

        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "project.json").write_text(
            json.dumps(generated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        shutil.copyfile(report_path, output_dir / "missing_inputs.md")
        print(f"PASS: Template-shaped project created with {len(generated['plants'])} plant(s).")
        print(f"project.json: {output_dir / 'project.json'}")
        print(f"missing inputs: {output_dir / 'missing_inputs.md'}")
        return 0


if __name__ == "__main__":
    raise SystemExit(run())
