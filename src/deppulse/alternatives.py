"""Curated built-in Alternatives catalog for high-risk / deprecated packages.

The catalog is deliberately small, hand-reviewed, and offline: it only answers for
packages a maintainer has actually researched. Anything else returns an honest
empty result plus a notice, never a fabricated suggestion.
"""

from __future__ import annotations

import re
from typing import get_args

from deppulse.models import AlternativeCandidate, Ecosystem

UNMAPPED_ALTERNATIVES_NOTE = "暂无内置替代映射，可使用横向对比台手动输入候选包对比真实指标。"


def _candidate(
    ecosystem: Ecosystem, name: str, reason: str, notes: str | None = None
) -> AlternativeCandidate:
    return AlternativeCandidate(ecosystem=ecosystem, name=name, reason=reason, notes=notes)


def _build(
    ecosystem: Ecosystem,
    entries: dict[str, tuple[tuple[str, str, str | None], ...]],
) -> dict[str, tuple[AlternativeCandidate, ...]]:
    return {
        source: tuple(_candidate(ecosystem, *candidate) for candidate in candidates)
        for source, candidates in entries.items()
    }


_NPM: dict[str, tuple[tuple[str, str, str | None], ...]] = {
    "request": (
        ("undici", "Node.js 官方维护的 HTTP 客户端，替代已弃用的 request。", None),
        ("got", "生态成熟、TypeScript 友好的 HTTP 客户端。", None),
    ),
    "moment": (
        ("dayjs", "API 高度兼容 moment，体积约为其 1/30。", None),
        ("date-fns", "函数式不可变日期工具库，可按需 tree-shaking。", None),
    ),
    "tslint": (
        ("eslint", "TSLint 已停止维护，官方推荐迁移到 ESLint。", None),
        ("typescript-eslint", "ESLint 的 TypeScript 官方插件集。", None),
    ),
    "node-uuid": (("uuid", "node-uuid 已改名为 uuid 并持续维护。", None),),
    "mkdirp": (
        (
            "fs-extra",
            "Node 10.12+ 的 fs.mkdir 已支持 recursive，fs-extra 还提供 ensureDir。",
            "也可直接使用标准库 fs.mkdir({ recursive: true })。",
        ),
    ),
    "rimraf": (
        ("fs-extra", "fs-extra 的 remove 提供跨平台递归删除能力。", None),
        ("del", "专注 glob 匹配删除的现代实现。", None),
    ),
    "colors": (
        ("picocolors", "无依赖、体积极小的终端颜色库。", None),
        ("chalk", "生态最广、维护活跃的终端样式库。", None),
    ),
    "faker": (
        (
            "@faker-js/faker",
            "社区维护的官方继任者，替代被作者破坏的 faker 包。",
            None,
        ),
    ),
    "querystring": (
        ("qs", "功能更完整、维护活跃的查询字符串解析库。", None),
    ),
    "node-sass": (
        ("sass", "Dart Sass 官方实现，node-sass 已弃用。", None),
        ("sass-embedded", "Dart Sass 的嵌入式高速发行版。", None),
    ),
    "gulp-util": (
        (
            "fancy-log",
            "gulp-util 已被拆分为多个单一职责包，fancy-log 负责日志输出。",
            None,
        ),
    ),
    "bower": (("npm", "Bower 已弃用，前端依赖统一交给 npm 管理。", None),),
    "jade": (("pug", "jade 已改名为 pug，模板引擎持续维护。", None),),
    "nomnom": (("commander", "维护活跃、API 现代的命令行参数解析库。", None),),
    "optimist": (("yargs", "optimist 的官方继任者，参数解析能力更强。", None),),
    "request-promise": (
        ("got", "request 系列已弃用，got 提供 Promise 原生 HTTP 请求。", None),
        ("undici", "Node.js 官方维护的 HTTP 客户端。", None),
    ),
    "natives": (
        ("ts-node", "natives 早已停止维护，现代 TS 运行工具链使用 ts-node。", None),
    ),
}

_PYPI: dict[str, tuple[tuple[str, str, str | None], ...]] = {
    "pypdf2": (("pypdf", "PyPDF2 已并入 pypdf 并持续修复安全问题。", None),),
    "nose": (("pytest", "nose 已停止维护，pytest 是社区标准测试框架。", None),),
    "mock": (
        (
            "pytest-mock",
            "与 pytest 集成良好的 mock 封装；Python 3 亦可直接用标准库 unittest.mock。",
            None,
        ),
    ),
    "pycrypto": (
        ("cryptography", "维护活跃、经过审计的密码学库。", None),
        ("pycryptodome", "PyCrypto 的 API 兼容继任实现。", None),
    ),
    "boto": (("boto3", "AWS 官方 SDK，boto 2.x 已进入维护终止。", None),),
    "chardet": (
        ("charset-normalizer", "更快、维护活跃的字符编码检测库。", None),
    ),
    "python-jose": (
        ("pyjwt", "维护活跃、被广泛审计的 JWT 实现。", None),
        ("authlib", "功能更完整的 OAuth/JWT 工具集。", None),
    ),
    "sklearn": (
        ("scikit-learn", "sklearn 只是弃用的占位包，正式包名为 scikit-learn。", None),
    ),
    "pep8": (("pycodestyle", "pep8 已改名为 pycodestyle 并持续维护。", None),),
    "mysql-python": (
        ("PyMySQL", "纯 Python 的 MySQL 驱动，活跃维护且易安装。", None),
        ("mysqlclient", "MySQL-python 的 C 扩展继任者。", None),
    ),
    "python-memcached": (
        ("pymemcache", "维护活跃、纯 Python 的 memcached 客户端。", None),
    ),
    "py-bcrypt": (("bcrypt", "py-bcrypt 已停止维护，改用 bcrypt 包。", None),),
    "oauth2": (
        ("oauthlib", "OAuth 1/2 请求签名与校验的标准实现。", None),
        ("authlib", "功能更完整的 OAuth 与 JWT 工具集。", None),
    ),
    "python-cjson": (
        ("orjson", "高性能 JSON 编解码库，维护活跃。", None),
        ("ujson", "成熟稳定的 C 加速 JSON 实现。", None),
    ),
}

_GO: dict[str, tuple[tuple[str, str, str | None], ...]] = {
    "github.com/gogo/protobuf": (
        (
            "google.golang.org/protobuf",
            "Protobuf 官方 Go 实现，gogo/protobuf 已停止更新。",
            None,
        ),
    ),
    "github.com/golang/lint": (
        (
            "honnef.co/go/tools",
            "golint 已停更，staticcheck 提供更完整的静态检查。",
            None,
        ),
    ),
    "github.com/dgrijalva/jwt-go": (
        (
            "github.com/golang-jwt/jwt/v5",
            "jwt-go 已停止维护，社区继任者修复了已知漏洞。",
            None,
        ),
    ),
    "github.com/satori/go.uuid": (
        ("github.com/google/uuid", "维护活跃、被广泛采用的 UUID 实现。", None),
    ),
    "github.com/gorilla/websocket": (
        (
            "github.com/coder/websocket",
            "gorilla/websocket 归档后由社区接手的继任实现。",
            None,
        ),
        ("nhooyr.io/websocket", "轻量、context 友好的 WebSocket 实现。", None),
    ),
    "github.com/golang/protobuf": (
        (
            "google.golang.org/protobuf",
            "golang/protobuf 已是官方新 API 的兼容包装层，新项目直接用官方模块。",
            None,
        ),
    ),
    "github.com/golang/mock": (
        (
            "go.uber.org/mock",
            "golang/mock 已归档，Uber 维护的 fork 是官方推荐继任者。",
            None,
        ),
    ),
    "github.com/coreos/etcd": (
        (
            "go.etcd.io/etcd/client/v3",
            "etcd 已迁移到 go.etcd.io 官方模块路径。",
            None,
        ),
    ),
    "github.com/mitchellh/mapstructure": (
        (
            "github.com/go-viper/mapstructure/v2",
            "mapstructure 已由 Viper 组织接手并发布 v2。",
            None,
        ),
    ),
    "github.com/golang/dep": (
        ("go mod", "dep 已废弃，Go Modules 成为官方依赖管理方案。", None),
    ),
}


CATALOG: dict[Ecosystem, dict[str, tuple[AlternativeCandidate, ...]]] = {
    "npm": _build("npm", _NPM),
    "pypi": _build("pypi", _PYPI),
    "go": _build("go", _GO),
}

_ECOSYSTEMS: tuple[str, ...] = get_args(Ecosystem)


def normalize_lookup_name(ecosystem: Ecosystem, package_name: str) -> str:
    """Normalize a lookup key: PEP 503 for PyPI, case-insensitive for npm and Go."""
    cleaned = package_name.strip()
    if ecosystem == "pypi":
        return re.sub(r"[-_.]+", "-", cleaned).lower()
    return cleaned.lower()


def catalog_packages() -> list[tuple[Ecosystem, str]]:
    """Return every (ecosystem, package) pair in the catalog, deterministically sorted."""
    pairs: list[tuple[Ecosystem, str]] = []
    for ecosystem, entries in CATALOG.items():
        pairs.extend((ecosystem, name) for name in entries)
    return sorted(pairs)


def suggest_alternatives(
    ecosystem: Ecosystem,
    package_name: str,
) -> tuple[list[AlternativeCandidate], str | None]:
    """Return curated replacement candidates, or an honest notice when unmapped."""
    if ecosystem not in _ECOSYSTEMS:
        raise ValueError(f"Unsupported ecosystem {ecosystem!r}; expected one of {_ECOSYSTEMS}.")

    normalized = normalize_lookup_name(ecosystem, package_name)
    if not normalized:
        raise ValueError("Package name must not be empty.")

    candidates = CATALOG[ecosystem].get(normalized)
    if candidates is None:
        return [], UNMAPPED_ALTERNATIVES_NOTE
    return list(candidates), None
