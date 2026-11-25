#!/usr/bin/env python3
"""为 HTML 原型准备真实演示数据。

每个仓库取回：基础信息、52 周提交数、issue 计数，写入 data/demo_repos.json。
原型优先实时调用公开接口，失败时回退到这份数据。
"""
import json
import subprocess
import time
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
API = "https://api.github.com"
REPOS = [
    "public-apis/public-apis",
    "microsoft/vscode",
    "torvalds/linux",
    "atom/atom",
    "a-RunShine/yijian-rili",
]


def curl(path, token):
    r = subprocess.run(
        ["curl", "-s", "-m", "20", "-H", f"Authorization: Bearer {token}"
         if token else "-H", "Accept: application/vnd.github+json", f"{API}{path}"],
        capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except Exception:
        return None


def get(path, token):
    out = subprocess.run(
        ["curl", "-s", "-m", "20", f"{API}{path}",
         "-H", f"Authorization: Bearer {token}"],
        capture_output=True, text=True).stdout
    try:
        return json.loads(out)
    except Exception:
        return None


def search_count(q, token):
    d = get(f"/search/issues?q={q}&per_page=1", token)
    return (d or {}).get("total_count")


def main():
    token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
    out = {"fetched_at": time.strftime("%Y-%m-%d %H:%M:%S%z"), "repos": []}

    for full in REPOS:
        base = get(f"/repos/{full}", token)
        if not base or "full_name" not in base:
            print(f"  skip {full}")
            continue
        part = get(f"/repos/{full}/stats/participation", token) or {}
        weeks = part.get("all", [])
        rec = {
            "id": base["id"],
            "full_name": base["full_name"],
            "description": base.get("description"),
            "language": base.get("language"),
            "stargazers_count": base["stargazers_count"],
            "forks_count": base["forks_count"],
            "open_issues_count": base["open_issues_count"],
            "archived": base["archived"],
            "has_issues": base["has_issues"],
            "pushed_at": base["pushed_at"],
            "updated_at": base["updated_at"],
            "commits_year": sum(weeks),
            "commits_4w": sum(weeks[-4:]) if weeks else None,
            "weeks": weeks,
        }
        if base["has_issues"]:
            o = search_count(f"repo:{full}+type:issue+state:open", token)
            c = search_count(f"repo:{full}+type:issue+state:closed", token)
            rec["issue_open"] = o
            rec["issue_closed"] = c
            rec["closure_rate"] = round(c / (o + c) * 100, 1) if (o is not None and (o + c)) else None
        else:
            rec["issue_open"] = None
            rec["issue_closed"] = None
            rec["closure_rate"] = None
        out["repos"].append(rec)
        print(f"  {full}: commits4w={rec['commits_4w']} closure={rec['closure_rate']} archived={rec['archived']}")

    (DATA / "demo_repos.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved data/demo_repos.json")


if __name__ == "__main__":
    main()
