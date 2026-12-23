"""默认进行非流式多轮对话，每轮显示响应时间。"""

import argparse
import json
import shlex
import statistics
import subprocess
from pathlib import Path


URL = "https://api.aicodemirror.net/v1/responses"
PROMPT = "解释快速排序的时间复杂度"
PAYLOAD = {
    "model": "gpt-6-astra",
    "stream": False,
    "reasoning": {"effort": "high"},
}


def read_key() -> str:
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.is_file():
        raise SystemExit(f"找不到 {path}")
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, _, value = line.partition("=")
        if name.strip() in ("AICODEMIRROR_API_KEY", "export AICODEMIRROR_API_KEY"):
            parts = shlex.split(value, comments=True)
            if len(parts) == 1 and parts[0]:
                return parts[0]
    raise SystemExit(".env 中缺少有效的 AICODEMIRROR_API_KEY")


def measure(key: str, timeout: int, messages: list[dict]) -> tuple[str, float, float] | None:
    # 将密钥和对话内容一起从标准输入传给 curl，避免在进程参数中暴露。
    body = json.dumps({**PAYLOAD, "input": messages}, ensure_ascii=False)
    config = (
        'header = ' + json.dumps(f"Authorization: Bearer {key}") + '\n'
        'data-binary = ' + json.dumps(body, ensure_ascii=False) + '\n'
    )
    command = [
        "curl", "--disable", "--silent", "--show-error",
        "--max-time", str(timeout), "--config", "-",
        "--header", "Content-Type: application/json",
        "--header", "Accept: application/json",
        "--write-out", "\n%{http_code} %{time_starttransfer} %{time_total}",
        URL,
    ]
    result = subprocess.run(command, input=config.encode(), capture_output=True)
    if result.returncode:
        print(f"请求失败 (curl {result.returncode})，本轮未保存。")
        return None

    raw, metrics = result.stdout.rsplit(b"\n", 1)
    http, first_byte, total = metrics.decode().split()
    print(f"HTTP {http} | 首字节 {float(first_byte):.3f} s | 总耗时 {float(total):.3f} s")
    if not http.startswith("2"):
        print("请求失败，本轮未保存。")
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        print("未收到有效的 JSON，本轮未保存。")
        return None
    if not isinstance(data, dict) or data.get("error") or data.get("status", "completed") != "completed":
        print("响应未完成，本轮未保存。")
        return None

    parts = []
    for item in data.get("output") or []:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if not isinstance(part, dict):
                continue
            text = part.get("refusal") if part.get("type") == "refusal" else part.get("text")
            if isinstance(text, str) and text.strip():
                parts.append(text)
    if not parts:
        print("未收到文本回复，本轮未保存。")
        return None
    reply = "\n".join(parts)
    print(f"助手 > {reply}")
    return reply, float(first_byte), float(total)


def chat(key: str, timeout: int) -> int:
    history = []
    print("每次请求会附带当前会话的文本历史。输入 /clear 清空，/exit 退出。")
    while True:
        try:
            prompt = input("你 > ").strip()
        except EOFError:
            return 0
        if prompt == "/exit":
            return 0
        if prompt == "/clear":
            history.clear()
            print("已清空本地历史")
            continue
        if not prompt:
            continue
        user = {"role": "user", "content": prompt}
        result = measure(key, timeout, [*history, user])
        if result:
            history.extend([user, {"role": "assistant", "content": result[0]}])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("-n", "--count", type=int, help="单独测速，指定独立请求次数")
    mode.add_argument("--chat", action="store_true", help="多轮对话，每轮单独计时（默认）")
    parser.add_argument("--timeout", type=int, default=180, help="单次超时秒数，默认 180")
    args = parser.parse_args()
    if (args.count is not None and args.count < 1) or args.timeout < 1:
        parser.error("请求次数和超时秒数必须为正数")

    key = read_key()
    print(f"{URL} | {PAYLOAD['model']} | reasoning={PAYLOAD['reasoning']['effort']} | stream=false")
    if args.count is None:
        return chat(key, args.timeout)

    times = []
    for i in range(args.count):
        print(f"[{i + 1}/{args.count}] {PROMPT}", flush=True)
        result = measure(key, args.timeout, [{"role": "user", "content": PROMPT}])
        if result:
            times.append(result[1:])
    print(f"成功 {len(times)}/{args.count}")
    if len(times) > 1:
        for label, values in zip(("首字节", "总耗时"), zip(*times)):
            print(f"{label}均值 {statistics.mean(values):.3f} s | 中位数 {statistics.median(values):.3f} s")
    return 0 if len(times) == args.count else 1


if __name__ == "__main__":
    raise SystemExit(main())
