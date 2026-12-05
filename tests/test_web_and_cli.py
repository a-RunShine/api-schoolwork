"""Tests for the Web Console shell, the CLI, and the GitHub Action example."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from deppulse import cli
from deppulse.app import STATIC_DIR, create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
INDEX_PATH = STATIC_DIR / "index.html"
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "deppulse-check.example.yml"

NOW = datetime(2026, 11, 25, 12, 0, 0, tzinfo=UTC)

GLOSSARY_PATH = REPO_ROOT / "GLOSSARY.md"

# 这些是界面必须出现的规范术语（GLOSSARY.md 里 **中文名（English）** 的形式）。
# 新增术语前先确认 UI 真的渲染它：后端标签与纯概念术语列在 UI_GLOSSARY_EXCLUDED 里。
UI_GLOSSARY_TERMS = (
    "健康分",
    "健康画像",
    "风险标签",
    "原始指标",
    "新鲜度",
    "维护响应",
    "活跃度",
    "社区热度",
    "维护集中度",
    "未映射",
    "不可评估",
    "已归档",
    "降级",
)
# 词表里有、但界面不直接显示的概念：健康等级/维度/权重/归一 是后端计算用语，
# 凭证/占位符/取数/快照 是数据获取概念，包/依赖清单/替代包/仓库/所有者/仓库标识 是
# 评估对象本身（界面用结构化字段表达），已弃用 只出现在 CLI 输出里。
UI_GLOSSARY_EXCLUDED = (
    "健康等级",
    "维度",
    "权重",
    "归一",
    "凭证",
    "占位符",
    "取数",
    "快照",
    "已弃用",
    "包",
    "依赖清单",
    "替代包",
    "仓库",
    "所有者",
    "仓库标识",
    "评估结果",
    "已评估",
)

# ---------------------------------------------------------------------------
# Web Console shell: GET /
# ---------------------------------------------------------------------------


def _console_html() -> str:
    with tempfile.TemporaryDirectory() as tmp, TestClient(
        create_app(db_path=Path(tmp) / "c.db")
    ) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    return response.text


def _function_body(html: str, name: str) -> str:
    """Slice a top-level function body out of the console script by brace matching."""
    match = re.search(rf"^  function {name}\(", html, re.MULTILINE)
    assert match is not None, f"missing function {name}()"
    start = html.index("{", match.start())
    depth = 0
    for index in range(start, len(html)):
        char = html[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return html[start : index + 1]
    raise AssertionError(f"unbalanced braces in {name}()")


def _glossary_chinese_terms() -> list[str]:
    """Parse GLOSSARY.md for the **中文名（English）** terms."""
    text = GLOSSARY_PATH.read_text(encoding="utf-8")
    return re.findall(r"\*\*([^（）*]+)（[A-Za-z][^）]*）\*\*", text)


def test_index_uses_glossary_terminology() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")

    # The term list is sourced from the glossary itself, so adding a term there cannot
    # silently leave the UI behind. Only the subset the console actually renders is
    # asserted; parsing failures show up as a missing term rather than a quiet pass.
    parsed = _glossary_chinese_terms()
    assert parsed, "GLOSSARY.md should expose at least one **中文名（English）** term"
    for term in UI_GLOSSARY_TERMS:
        assert term in parsed, f"{term} is no longer a **中文名（English）** entry in GLOSSARY.md"
        assert term not in UI_GLOSSARY_EXCLUDED
        assert term in html, f"界面缺少规范术语：{term}（见 GLOSSARY.md）"


def test_index_keeps_chinese_ui_language() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")

    # Guard against flipping the console to English wholesale. Current count is 631;
    # the floor leaves room for copy edits while any translation sweep blows past it.
    chinese = len(re.findall(r"[\u4e00-\u9fff]", html))
    assert chinese >= 400, f"index.html 只有 {chinese} 个中文字符，界面可能被整体改成英文了"

    # The console's own product nouns. These are not glossary entries (the glossary
    # covers domain concepts, not UI affordances), but they are fixed vocabulary: if
    # they turn into "Scan"/"Compare"/"packages", the interface has been translated.
    # Whole sentences are deliberately not asserted here.
    for label in ("清单体检", "横向对比", "个包", "个仓库", "项风险"):
        assert label in html, f"界面缺少中文产品名词：{label}"


def test_index_returns_html_with_both_tabs_and_api_paths() -> None:
    html = _console_html()

    assert "<!DOCTYPE html>" in html
    assert 'lang="zh-CN"' in html
    # Tab 1 — manifest scanner, Tab 2 — package compare. The element ids and the
    # tab/panel wiring are the contract; the visible labels are copy and may change.
    for marker in (
        'id="tab-scan"',
        'id="tab-compare"',
        'id="panel-scan"',
        'id="panel-compare"',
    ):
        assert marker in html
    # The English sub-labels must not come back.
    for banned in ("Manifest Scanner", "Package Compare"):
        assert banned not in html
    # The console talks only to the documented public API routes.
    for path in ("/api/analyze/manifest", "/api/scans", "/api/packages/compare", "/api/quota"):
        assert path in html
    assert "/export?format=" in html
    assert "format=json" not in html, "export format must be built from a variable, not hardcoded"
    assert "markdown" in html


def test_index_exposes_required_ui_structures() -> None:
    html = _console_html()

    # Structural anchors the console renders into: KPI strip, filter toolbar, scan
    # table body and per-package detail drawer. Their labels are copy, not contract.
    for element_id in ("kpis", "toolbar", "scan-rows", "detail-panel"):
        assert f'id="{element_id}"' in html

    # Filter buttons are keyed by data-filter; non-score rows are classified by status
    # or verdict reason instead of by their display text, and renamed repos are
    # surfaced from the previous_names field.
    for filter_key in ("all", "risk", "unmapped"):
        assert f'data-filter="{filter_key}"' in html

    # Rows are classified by the single outcome status and reason, never by old
    # item-level fields.
    for marker in (
        'outcome.status === "unmapped"',
        'outcome.reason === "unsupported_host"',
        "item.outcome",
    ):
        assert marker in html

    # Author concentration must appear in both render passes: a plain count would stay
    # green even if the detail view lost it and only the compare table kept it.
    detail_body = _function_body(html, "renderDetail")
    compare_body = _function_body(html, "renderCompare")
    assert "top_author_share" in detail_body, "renderDetail must render author concentration"
    assert "top_author_share" in compare_body, "renderCompare must render author concentration"
    assert "previous_names" in html

    # Sample manifests and quick presets must be built in (offline demo).
    for marker in (
        "package.json",
        "requirements.txt",
        "pyproject.toml",
        "go.mod",
        "request",
        "undici",
        "got",
        "moment",
        "dayjs",
        "date-fns",
        "pypdf2",
        "pypdf",
    ):
        assert marker in html


def test_index_is_offline_and_theme_aware() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")

    assert "prefers-color-scheme" in html
    assert "cdn." not in html.lower()
    assert "unpkg" not in html.lower()
    assert "jsdelivr" not in html.lower()
    # Flat surfaces: no gradients, no decorative drop shadows, no blur.
    assert "linear-gradient" not in html
    assert "radial-gradient" not in html
    assert "filter: blur" not in html
    assert "drop-shadow" not in html
    # Inline SVG icons instead of an icon webfont.
    assert '<symbol id="i-' in html


def test_index_never_leaks_credentials_or_placeholders() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")

    for pattern in (
        r"ghp_[A-Za-z0-9]{8,}",
        r"gho_[A-Za-z0-9]{8,}",
        r"github_pat_[A-Za-z0-9_]{8,}",
        r"Authorization:\s*Bearer\s+\S+",
        r"GITHUB_TOKEN\s*=",
        r"\{\{GITHUB_TOKEN\}\}",
        r'<input[^>]+type="password"',
    ):
        assert not re.search(pattern, html), pattern

    # It may name the env var, but only to state that it stays server-side: the shell
    # itself must never build an Authorization header or persist a token in the browser.
    # Storage itself is fine (future "remember filters" features need it); storing a
    # credential is not, so the pattern under test is a token assignment, not the API name.
    assert "GITHUB_TOKEN" in html
    assert "Authorization:" not in html, "the shell must never build an Authorization header"
    for banned in (
        r"localStorage\.setItem\([^)]*token",
        r"sessionStorage\.setItem\([^)]*token",
        r"document\.cookie\s*=\s*[^;]*token",
    ):
        assert not re.search(banned, html, re.IGNORECASE), (
            f"the shell must not store credentials: {banned}"
        )


def test_index_escapes_untrusted_text() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")

    assert "function esc(" in html
    assert ".replace(/&/g" in html
    assert ".replace(/</g" in html
    assert "esc(item.package.name)" in html
    assert "esc(mapping.repo_full_name)" in html
    assert "textContent" in html


def test_index_script_is_syntactically_valid() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")
    match = re.search(r"<script>(.*?)</script>", html, re.DOTALL)
    assert match is not None
    script = match.group(1)

    node = shutil.which("node")
    if node is None:
        _assert_balanced(script)
        return

    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as handle:
        handle.write(script)
        script_path = Path(handle.name)
    try:
        result = subprocess.run(
            [node, "--check", str(script_path)],
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        script_path.unlink(missing_ok=True)
    assert result.returncode == 0, result.stderr


def _assert_balanced(script: str) -> None:
    for opener, closer in (("{", "}"), ("(", ")"), ("[", "]")):
        assert script.count(opener) == script.count(closer), (opener, closer)


def test_static_mount_serves_index() -> None:
    with tempfile.TemporaryDirectory() as tmp, TestClient(
        create_app(db_path=Path(tmp) / "c.db")
    ) as client:
        response = client.get("/static/index.html")
    assert response.status_code == 200
    assert "DepPulse" in response.text


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _flag(code: str, label: str) -> dict:
    return {"code": code, "severity": "high", "label": label, "message": label, "evidence": {}}


def _scan_payload(*, flags: list[dict] | None = None, score: int | None = 82) -> dict:
    risk_flags = flags or []
    return {
        "scan_id": "scan123",
        "manifest_type": "package.json",
        "filename": "package.json",
        "ecosystem": "npm",
        "total_packages": 1,
        "assessed_count": 1,
        "not_assessable_count": 0,
        "unmapped_count": 0,
        "flagged_count": len(risk_flags),
        "unique_repos_count": 1,
        "degraded": False,
        "created_at": NOW.isoformat(),
        "assessed_at": NOW.isoformat(),
        "items": [
            {
                "package": {"ecosystem": "npm", "name": "request", "version": "2.88.2"},
                "mapping": {
                    "ecosystem": "npm",
                    "name": "request",
                    "repo_host": "github.com",
                    "repo_full_name": "request/request",
                    "database_id": 10101,
                },
                "repository": {"database_id": 10101, "full_name": "request/request"},
                "outcome": {
                    "status": "assessed",
                    "reason": None,
                    "verdict": {
                        "score": score,
                        "grade": "良好",
                        "grade_note": "活跃维护，可以放心依赖。",
                        "profile": {
                            "activity": 80,
                            "maintenance": 70,
                            "community": 60,
                            "freshness": 50,
                        },
                        "assessed_at": NOW.isoformat(),
                    },
                    "risk_flags": risk_flags,
                    "degradation": None,
                    "message": None,
                },
                "alternatives": [],
            }
        ],
        "quota": {
            "token_configured": True,
            "mode": "authenticated",
            "limit": 5000,
            "remaining": 4321,
        },
    }


def _client_for(handler, *, markdown: str = "# report") -> httpx.Client:
    def transport(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/export"):
            return httpx.Response(200, text=markdown)
        return handler(request)

    return httpx.Client(transport=httpx.MockTransport(transport))


def _manifest(tmp_path: Path) -> Path:
    path = tmp_path / "package.json"
    path.write_text(json.dumps({"dependencies": {"request": "^2.88.2"}}), encoding="utf-8")
    return path


def _run(tmp_path: Path, *extra: str, handler=None):
    stdout, stderr = io.StringIO(), io.StringIO()
    client = _client_for(handler or (lambda request: httpx.Response(200, json=_scan_payload())))
    code = cli.run(
        [str(_manifest(tmp_path)), "--api-url", "http://api.test", *extra],
        client=client,
        stdout=stdout,
        stderr=stderr,
    )
    client.close()
    return code, stdout.getvalue(), stderr.getvalue()


def test_cli_clean_manifest_exits_zero_with_text_output(tmp_path) -> None:
    code, out, err = _run(tmp_path)

    assert code == cli.EXIT_OK
    assert "DepPulse 依赖清单体检" in out
    assert "request@2.88.2" in out
    assert "request/request" in out
    assert "82" in out
    assert err == ""


def test_cli_text_shows_degradation_reason(tmp_path) -> None:
    payload = _scan_payload()
    payload["items"][0]["outcome"] = {
        "status": "degraded",
        "reason": None,
        "verdict": None,
        "risk_flags": [],
        "degradation": {
            "code": "upstream_unavailable",
            "message": "GITHUB_TOKEN 未配置，无法执行 GraphQL 批量取数",
        },
        "message": None,
    }

    code, out, _err = _run(
        tmp_path, handler=lambda request: httpx.Response(200, json=payload)
    )

    assert code == cli.EXIT_OK
    assert "降级" in out
    assert "GITHUB_TOKEN 未配置" in out


def test_cli_text_quota_line_matches_payload_mode_and_reason(tmp_path) -> None:
    payload = _scan_payload()
    payload["quota"] = {
        "token_configured": True,
        "mode": "rate_limited",
        "degraded": True,
        "rate_limited": True,
        "degraded_reason": "GitHub GraphQL 配额已耗尽，返回降级结果",
        "limit": 5000,
        "remaining": 0,
    }

    code, out, _err = _run(
        tmp_path, handler=lambda request: httpx.Response(200, json=payload)
    )

    assert code == cli.EXIT_OK
    assert "mode=rate_limited" in out
    assert "remaining=0/5000" in out
    assert "降级原因  GitHub GraphQL 配额已耗尽，返回降级结果" in out


def test_cli_text_shows_not_assessable_message(tmp_path) -> None:
    payload = _scan_payload()
    payload["items"][0]["outcome"] = {
        "status": "not_assessable",
        "reason": "unsupported_host",
        "verdict": None,
        "risk_flags": [],
        "degradation": None,
        "message": "仓库托管于 gitlab.com，当前仅支持 GitHub 仓库健康度取数",
    }

    code, out, _err = _run(
        tmp_path, handler=lambda request: httpx.Response(200, json=payload)
    )

    assert code == cli.EXIT_OK
    assert "暂不支持" in out
    assert "仓库托管于 gitlab.com" in out


def test_cli_fails_on_archived_flag(tmp_path) -> None:
    payload = _scan_payload(flags=[_flag("archived", "仓库已归档")])
    code, out, err = _run(tmp_path, handler=lambda request: httpx.Response(200, json=payload))

    assert code == cli.EXIT_RISK
    assert "命中 --fail-on" in out
    assert "archived" in err


def test_cli_fails_on_bus_factor_one(tmp_path) -> None:
    payload = _scan_payload(flags=[_flag("bus_factor_1", "单点维护风险")])
    code, out, err = _run(
        tmp_path,
        "--fail-on",
        "archived,bus_factor_1",
        handler=lambda request: httpx.Response(200, json=payload),
    )

    assert code == cli.EXIT_RISK
    assert "bus_factor_1" in err


def test_cli_ignores_flags_outside_fail_on(tmp_path) -> None:
    payload = _scan_payload(flags=[_flag("stale_180d", "长期未推送代码")])
    code, _out, _err = _run(
        tmp_path,
        "--fail-on",
        "archived",
        handler=lambda request: httpx.Response(200, json=payload),
    )

    assert code == cli.EXIT_OK


def test_cli_missing_manifest_exits_two(tmp_path) -> None:
    stdout, stderr = io.StringIO(), io.StringIO()
    code = cli.run(
        [str(tmp_path / "nope.json"), "--api-url", "http://api.test"],
        client=_client_for(lambda request: httpx.Response(200, json=_scan_payload())),
        stdout=stdout,
        stderr=stderr,
    )

    assert code == cli.EXIT_ERROR
    assert "manifest not found" in stderr.getvalue()


def test_cli_http_error_exits_two(tmp_path) -> None:
    code, _out, err = _run(
        tmp_path, handler=lambda request: httpx.Response(422, json={"detail": {"message": "bad"}})
    )

    assert code == cli.EXIT_ERROR
    assert "HTTP 422" in err
    assert "bad" in err


def test_cli_transport_error_exits_two(tmp_path) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host", request=request)

    code, _out, err = _run(tmp_path, handler=boom)

    assert code == cli.EXIT_ERROR
    assert "failed" in err


def test_cli_json_output_is_full_scan(tmp_path) -> None:
    code, out, _err = _run(tmp_path, "--format", "json")

    assert code == cli.EXIT_OK
    payload = json.loads(out)
    assert payload["scan_id"] == "scan123"
    assert payload["items"][0]["outcome"]["verdict"]["score"] == 82


def test_cli_markdown_output_requests_export(tmp_path) -> None:
    code, out, _err = _run(tmp_path, "--format", "markdown")

    assert code == cli.EXIT_OK
    assert out.strip() == "# report"


def test_cli_posts_manifest_to_analyze_endpoint(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_scan_payload())

    _run(tmp_path, handler=handler)

    assert len(seen) == 1
    assert seen[0].method == "POST"
    assert str(seen[0].url) == "http://api.test/api/analyze/manifest"
    body = json.loads(seen[0].content)
    assert "request" in body["content"]
    assert body["filename"] == "package.json"


# ---------------------------------------------------------------------------
# GitHub Action example
# ---------------------------------------------------------------------------


def test_workflow_example_is_valid_and_lean() -> None:
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    lines = [
        line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")
    ]

    assert 15 <= len(lines) <= 26
    assert re.search(r"^on:\s*$", text, re.MULTILINE)
    assert re.search(r"^\s{2}pull_request:\s*$", text, re.MULTILINE)
    for path in ("package.json", "requirements.txt", "pyproject.toml", "go.mod"):
        assert path in text
    # Trigger only on manifest changes, not on every push.
    assert "pull_request" in text and "push:" not in text
    # Calls the CLI against the API; no GitHub App or receiver server needed.
    assert "python -m deppulse.cli" in text
    assert "--fail-on" in text
    assert "webhook" not in text.lower()
    # Tabs would be invalid YAML indentation.
    assert "\t" not in text


# ---------------------------------------------------------------------------
# Console rendering regressions (Unsampled Bus Factor, unsupported host, quota wording)
# ---------------------------------------------------------------------------


def test_index_renders_unsampled_bus_factor_instead_of_zero() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")

    # Both renderDetail and renderCompare must guard on a missing sample.
    assert html.count("未采样") >= 2
    assert "recent_human_commits === null" in html
    assert "recent_human_commits === undefined" in html
    assert "recent_human_commits !== null" in html
    assert "0 次人类提交" not in html
    assert "— 次人类提交" not in html


def test_index_distinguishes_unsupported_host_from_unmapped() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")

    # An unsupported host and an unmapped package are different failure modes and must take
    # different branches in itemScore(), so neither is silently reported as "no score".
    unsupported = html.find('outcome.reason === "unsupported_host"')
    unmapped = html.find('outcome.status === "unmapped"')
    assert unsupported != -1, "itemScore must branch on unsupported_host"
    assert unmapped != -1, "itemScore must branch on unmapped"
    assert unsupported < unmapped, "unsupported_host must be handled before the unmapped branch"
    # The two branches return different structures: an unsupported host carries the host
    # name in its sub-line, an unmapped package reports that no public repo exists.
    for branch in ('sub: (mapping.repo_host || "非 GitHub 平台")', 'sub: "无公开仓库"'):
        assert branch in html
    # The user-facing explanation for an unsupported host is rendered next to the package
    # row; this is a behaviour guard (the reason must surface, not just the score).
    assert "暂不支持" in html
    assert "暂不支持该托管平台" in html


def test_index_and_service_use_quota_exhausted_terminology() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")
    service_source = (REPO_ROOT / "src" / "deppulse" / "service.py").read_text(encoding="utf-8")

    # The banned term must not come back on either surface.
    for text in (html, service_source):
        assert "限流" not in text
    # Backend copy is a contract: service.py must use the agreed term.
    assert "配额耗尽" in service_source
    # Console copy is also a contract: an exhausted upstream quota must tell the user that
    # results may come from cache, not just flip a dot colour.
    assert "上游配额耗尽" in html
    # The quota indicator is driven by quota.degraded (which already includes rate
    # limiting) plus mode; it must not re-derive degradation from rate_limited.
    assert "quota.degraded" in html
    assert "quota.degraded_reason" in html
    assert 'quota.mode === "rate_limited"' in html
    assert "quota.rate_limited" not in html
    assert "quota.token_configured" not in html
    # The scan meta is driven by scan.degraded, not by the quota payload.
    assert "scan.degraded" in html


def test_pyproject_declares_deppulse_console_script() -> None:
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert "[project.scripts]" in pyproject
    assert 'deppulse = "deppulse.cli:main"' in pyproject


def test_cli_reads_risk_flags_only_from_outcome(tmp_path) -> None:
    flag = _flag("deprecated", "包已弃用")
    payload = _scan_payload(flags=[flag])
    code, out, err = _run(tmp_path, handler=lambda request: httpx.Response(200, json=payload))

    assert code == cli.EXIT_RISK
    assert "- request: deprecated\n" in out
    assert "request(deprecated)" in err


