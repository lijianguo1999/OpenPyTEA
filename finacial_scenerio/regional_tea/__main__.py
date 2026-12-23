import argparse
from pathlib import Path
from . import CASES, PILOT, OUT
from .profile import case_paths
from .economics import economic_profile
from .run import prepare, run
from paper_uq import save

parser = argparse.ArgumentParser(description="标准提取目录 → 单年地区 LCOP / UQ")
parser.add_argument("paper", help="论文目录路径或标准目录下的论文 ID")
parser.add_argument("--check", action="store_true")
parser.add_argument("--advise", action="store_true", help="将经济条目依据提交模型审核并缓存")
parser.add_argument("--year", type=int, default=2024)
parser.add_argument("--samples", type=int, default=2000)
parser.add_argument("--seed", type=int, default=42)
parser.add_argument("--regions", nargs="+", default=PILOT)
args = parser.parse_args()
case = Path(args.paper)
if not case.is_dir():
    case = case_paths().get(args.paper, CASES / case)
if args.check:
    _, profile = prepare(case, args.advise)
    dest = OUT / profile["paper"] / "scenario_profile.json"
    save(dest, profile)
    save(dest.with_name("economic_profile.json"), economic_profile(profile))
    print(
        dest,
        len(profile["routes"]),
        "条路线",
        profile["errors"][:6] or "通过",
    )
else:
    folder = run(
        case,
        args.year,
        args.regions,
        args.samples,
        args.seed,
        lambda i, r: print(i + 1, r, flush=True),
        args.advise,
    )
    print(folder, flush=True)
    from .analysis.publish import analyze, export

    uid = analyze(folder)
    print("分析记录", uid, flush=True)
    export(uid)
