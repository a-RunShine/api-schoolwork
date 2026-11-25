#!/usr/bin/env python3
"""实测 open_issues_count 与真实 issue/PR 计数的差异，结果写入 data/issues_probe.json。

报告中的相关数字全部从该文件读取，保证文档与实测数据始终一致。
"""
import json
import subprocess
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
API = "https://api.github.com"


def get(path, token):
    out = subprocess.run(
        ["curl", "-s", "-m", "15", "-H", f"Authorization: Bearer {token}", f"{API}{path}"],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads(out)


def count(q, token):
    return get(f"/search/issues?q={q}&per_page=1", token).get("total_count")


def main():
    token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
    result = {"probed_at": None, "repos": []}
    import time
    result["probed_at"] = time.strftime("%Y-%m-%d %H:%M:%S%z")

    for repo in ("public-apis/public-apis", "microsoft/vscode"):
        base = get(f"/repos/{repo}", token)
        open_issue = count(f"repo:{repo}+type:issue+state:open", token)
        closed_issue = count(f"repo:{repo}+type:issue+state:closed", token)
        open_pr = count(f"repo:{repo}+type:pr+state:open", token)
        rate = closed_issue / (open_issue + closed_issue) if (open_issue + closed_issue) else None
        result["repos"].append({
            "repo": repo,
            "open_issues_count": base["open_issues_count"],
            "open_issue": open_issue,
            "closed_issue": closed_issue,
            "open_pr": open_pr,
            "closure_rate": round(rate * 100, 1) if rate is not None else None,
            "stargazers_count": base["stargazers_count"],
        })
        print(f"{repo}: open_issues_count={base['open_issues_count']} "
              f"issue_open={open_issue} pr_open={open_pr} closure={rate*100:.1f}%")

    (DATA / "issues_probe.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved data/issues_probe.json")


if __name__ == "__main__":
    main()
