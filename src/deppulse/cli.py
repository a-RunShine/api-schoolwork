"""Command-line entrypoint for scanning a dependency manifest against a DepPulse API.

Usage::

    python -m deppulse.cli package.json --api-url http://127.0.0.1:8000 \
        --format text --fail-on archived,bus_factor_1

Exit codes: 0 clean, 1 a --fail-on Risk Flag matched, 2 for a missing/unreadable
manifest or an HTTP/transport error.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO

import httpx

DEFAULT_API_URL = "http://127.0.0.1:8000"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_FAIL_ON = ("archived", "deprecated", "yanked", "bus_factor_1")

EXIT_OK = 0
EXIT_RISK = 1
EXIT_ERROR = 2


class CliError(Exception):
    """Recoverable CLI failure that maps to exit code 2."""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m deppulse.cli",
        description="Submit a dependency manifest to DepPulse and fail CI on risky packages.",
    )
    parser.add_argument(
        "manifest_path",
        help="Path to package.json, requirements.txt, pyproject.toml, or go.mod.",
    )
    parser.add_argument(
        "--api-url",
        default=DEFAULT_API_URL,
        help=f"DepPulse API base URL (default: {DEFAULT_API_URL}).",
    )
    parser.add_argument(
        "--format",
        default="text",
        choices=("text", "json", "markdown"),
        help="Output format (default: text).",
    )
    parser.add_argument(
        "--fail-on",
        default=",".join(DEFAULT_FAIL_ON),
        help="Comma-separated Risk Flag codes that make the command exit 1.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"HTTP timeout in seconds (default: {DEFAULT_TIMEOUT_SECONDS}).",
    )
    return parser


def parse_fail_on(raw: str) -> list[str]:
    """Normalize a comma-separated --fail-on value into unique ordered codes."""
    codes: list[str] = []
    for part in (raw or "").split(","):
        code = part.strip()
        if code and code not in codes:
            codes.append(code)
    return codes


def _read_manifest(path: Path) -> str:
    if not path.is_file():
        raise CliError(f"manifest not found: {path}")
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CliError(f"cannot read manifest {path}: {exc}") from exc


def _post_manifest(
    client: httpx.Client,
    api_url: str,
    content: str,
    filename: str,
) -> dict[str, Any]:
    url = api_url.rstrip("/") + "/api/analyze/manifest"
    payload = {"content": content, "filename": filename}
    try:
        response = client.post(url, json=payload)
    except httpx.HTTPError as exc:
        raise CliError(f"request to {url} failed: {exc}") from exc

    if response.status_code >= 400:
        detail = _error_message(response)
        raise CliError(f"API returned HTTP {response.status_code}: {detail}")

    try:
        data = response.json()
    except ValueError as exc:
        raise CliError("API returned a non-JSON response.") from exc
    if not isinstance(data, dict):
        raise CliError("API returned an unexpected payload shape.")
    return data


def _error_message(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        return response.text.strip() or "no detail"
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("reason") or detail)
    return str(detail) if detail else (response.text.strip() or "no detail")


def _fetch_markdown(client: httpx.Client, api_url: str, scan_id: str) -> str:
    url = api_url.rstrip("/") + f"/api/scans/{scan_id}/export?format=markdown"
    response = client.get(url)
    if response.status_code >= 400:
        raise CliError(f"markdown export failed with HTTP {response.status_code}")
    return response.text


def _outcome(item: dict[str, Any]) -> dict[str, Any]:
    return item.get("outcome") or {}


def _risk_flags(item: dict[str, Any]) -> list[str]:
    return [
        str(flag.get("code"))
        for flag in _outcome(item).get("risk_flags") or []
        if flag.get("code")
    ]


def find_matching_risks(result: dict[str, Any], fail_on: Sequence[str]) -> list[dict[str, Any]]:
    """Return per-package summaries for items whose flags intersect fail_on."""
    wanted = set(fail_on)
    matches: list[dict[str, Any]] = []
    for item in result.get("items") or []:
        hits = [code for code in _risk_flags(item) if code in wanted]
        if not hits:
            continue
        package = item.get("package") or {}
        matches.append(
            {
                "package": str(package.get("name") or "?"),
                "version": package.get("version"),
                "codes": hits,
                "labels": [
                    str(flag.get("label") or flag.get("code"))
                    for flag in _outcome(item).get("risk_flags") or []
                    if flag.get("code") in hits
                ],
            }
        )
    return matches


def _package_label(item: dict[str, Any]) -> str:
    package = item.get("package") or {}
    label = str(package.get("name") or "?")
    if package.get("version"):
        label += "@" + str(package["version"])
    return label


def _outcome_notes(result: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    for item in result.get("items") or []:
        outcome = _outcome(item)
        degradation = outcome.get("degradation") or {}
        message = degradation.get("message") or outcome.get("message")
        if message:
            notes.append(f"  - {_package_label(item)}: {message}")
    return notes


def _score_cell(item: dict[str, Any]) -> str:
    outcome = _outcome(item)
    status = outcome.get("status")
    verdict = outcome.get("verdict") or {}
    if status == "unmapped":
        return "未映射"
    if status == "degraded":
        return "— 降级"
    if status == "not_assessable":
        if outcome.get("reason") == "unsupported_host":
            return "— 暂不支持"
        return "— 不可评估"
    return str(verdict.get("score"))


def render_text(result: dict[str, Any], matches: Sequence[dict[str, Any]]) -> str:
    """Render a compact human-readable scan report."""
    lines: list[str] = []
    lines.append("DepPulse 依赖清单体检")
    lines.append("=" * 46)
    lines.append(f"清单类型   {result.get('manifest_type', '?')}")
    if result.get("filename"):
        lines.append(f"文件名     {result['filename']}")
    lines.append(f"扫描 ID    {result.get('scan_id', '?')}")
    summary = (
        "包总数     {total}  已评估 {assessed}  风险 {flagged}  "
        "不可评估 {na}  未映射 {unmapped}"
    )
    lines.append(
        summary.format(
            total=result.get("total_packages", 0),
            assessed=result.get("assessed_count", 0),
            flagged=result.get("flagged_count", 0),
            na=result.get("not_assessable_count", 0),
            unmapped=result.get("unmapped_count", 0),
        )
    )
    lines.append(f"去重仓库   {result.get('unique_repos_count', 0)}")
    lines.append("")

    headers = ("包", "仓库", "健康分", "等级", "风险标签")
    rows: list[tuple[str, ...]] = []
    for item in result.get("items") or []:
        mapping = item.get("mapping") or {}
        outcome = _outcome(item)
        verdict = outcome.get("verdict") or {}
        rows.append(
            (
                _package_label(item),
                str(mapping.get("repo_full_name") or "未映射"),
                _score_cell(item),
                str(verdict.get("grade") or "-"),
                ", ".join(
                    str(flag.get("label") or flag.get("code"))
                    for flag in outcome.get("risk_flags") or []
                )
                or "-",
            )
        )

    if rows:
        widths = [
            max(len(headers[index]), *(len(row[index]) for row in rows))
            for index in range(len(headers))
        ]
    else:
        widths = [len(header) for header in headers]
    lines.append("  ".join(headers[index].ljust(widths[index]) for index in range(len(headers))))
    lines.append("  ".join("-" * widths[index] for index in range(len(headers))))
    for row in rows:
        lines.append("  ".join(row[index].ljust(widths[index]) for index in range(len(headers))))

    notes = _outcome_notes(result)
    if notes:
        lines.append("")
        lines.append("状态说明：")
        lines.extend(notes)

    lines.append("")
    if matches:
        lines.append(f"命中 --fail-on 的包（{len(matches)} 个）：")
        for match in matches:
            lines.append(f"  - {match['package']}: {', '.join(match['codes'])}")
    else:
        lines.append("未命中 --fail-on 风险标签。")

    quota = result.get("quota") or {}
    if quota:
        lines.append("")
        lines.append(
            "配额  token_configured={token}  mode={mode}  remaining={remaining}/{limit}".format(
                token=quota.get("token_configured"),
                mode=quota.get("mode"),
                remaining=quota.get("remaining"),
                limit=quota.get("limit"),
            )
        )
        if quota.get("degraded_reason"):
            lines.append(f"降级原因  {quota['degraded_reason']}")
    return "\n".join(lines)


def run(
    argv: Sequence[str] | None = None,
    *,
    client: httpx.Client | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Execute the CLI and return its process exit code."""
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    args = _build_parser().parse_args(list(argv) if argv is not None else None)

    manifest_path = Path(args.manifest_path)
    fail_on = parse_fail_on(args.fail_on)

    try:
        content = _read_manifest(manifest_path)
        owned_client = client is None
        http_client = client or httpx.Client(timeout=args.timeout)
        try:
            result = _post_manifest(http_client, args.api_url, content, manifest_path.name)
            matches = find_matching_risks(result, fail_on)
            if args.format == "json":
                print(json.dumps(result, ensure_ascii=False, indent=2), file=out)
            elif args.format == "markdown":
                scan_id = str(result.get("scan_id", ""))
                print(_fetch_markdown(http_client, args.api_url, scan_id), file=out)
            else:
                print(render_text(result, matches), file=out)
        finally:
            if owned_client:
                http_client.close()
    except CliError as exc:
        print(f"deppulse: {exc}", file=err)
        return EXIT_ERROR

    if matches:
        print(
            "deppulse: risk flags matched --fail-on: "
            + ", ".join(f"{m['package']}({','.join(m['codes'])})" for m in matches),
            file=err,
        )
        return EXIT_RISK
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Console entrypoint wrapper."""
    return run(argv)


if __name__ == "__main__":
    sys.exit(main())
