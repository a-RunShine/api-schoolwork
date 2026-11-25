#!/usr/bin/env python3
"""抓取真实的 HTTP 请求/响应原始报文，供报告截图与文档引用。

所有数据来自真实网络调用，不做任何伪造。脱敏只作用于 Authorization 头。
"""
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
DATA.mkdir(parents=True, exist_ok=True)

HOST = "api.github.com"
PORT = 443


def mask_auth(value: str) -> str:
    """把 token 脱敏为前缀 + 掩码 + 后 4 位。"""
    m = re.match(r"^(Bearer|token)\s+(\S+)$", value, re.I)
    if not m:
        return value
    scheme, tok = m.group(1), m.group(2)
    prefix = tok.split("_")[0] + "_" if "_" in tok[:8] else ""
    last4 = tok[-4:]
    return f"{scheme} {prefix}{'*' * 24}{last4}"


def raw_request(method, path, headers=None, body=None, timeout=15):
    """用原始 socket 发一次请求，同时拿回实际发出的请求字节和收到的响应字节。"""
    headers = list(headers or [])
    if not any(h.lower().startswith("user-agent:") for h in headers):
        headers.append("User-Agent: curl/8.7.1")
    lines = [f"{method} {path} HTTP/1.1", f"Host: {HOST}"]
    lines += headers
    lines.append("Connection: close")
    req_bytes = ("\r\n".join(lines) + "\r\n\r\n").encode()
    if body:
        req_bytes += body

    ctx = ssl.create_default_context()
    with socket.create_connection((HOST, PORT), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=HOST) as tls:
            tls.sendall(req_bytes)
            chunks = []
            while True:
                buf = tls.recv(65536)
                if not buf:
                    break
                chunks.append(buf)
            resp_bytes = b"".join(chunks)

    head, _, rest = resp_bytes.partition(b"\r\n\r\n")
    head_text = head.decode("iso-8859-1")
    status_line = head_text.split("\r\n")[0]
    resp_headers = head_text.split("\r\n")[1:]

    # 处理 chunked
    if any(h.lower().startswith("transfer-encoding: chunked") for h in resp_headers):
        body_bytes = _dechunk(rest)
    else:
        body_bytes = rest

    return {
        "request_text": req_bytes.decode("iso-8859-1").replace("\r\n", "\n").rstrip(),
        "status_line": status_line,
        "response_headers": resp_headers,
        "body": body_bytes,
        "sent_at": time.strftime("%Y-%m-%d %H:%M:%S%z"),
    }


def _dechunk(data: bytes) -> bytes:
    out = bytearray()
    while True:
        idx = data.find(b"\r\n")
        if idx < 0:
            break
        size = int(data[:idx].split(b";")[0], 16)
        if size == 0:
            break
        out += data[idx + 2: idx + 2 + size]
        data = data[idx + 2 + size + 2:]
    return bytes(out)


def pretty_json(raw: bytes):
    try:
        return json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
    except Exception:
        return raw.decode("utf-8", "replace")


def pick_headers(resp):
    keep = [
        "content-type", "content-length", "cache-control", "etag",
        "x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-used",
        "x-ratelimit-reset", "x-ratelimit-resource", "x-github-media-type",
        "x-github-request-id", "x-oauth-scopes", "vary",
        "access-control-allow-origin", "x-frame-options", "strict-transport-security",
    ]
    out = []
    for h in resp["response_headers"]:
        name = h.split(":", 1)[0].lower()
        if name in keep:
            out.append(h)
    return out


def save(name, payload):
    path = DATA / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  saved {name}: {path.stat().st_size} bytes")
    return path


def main():
    token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
    print("capture start", time.strftime("%Y-%m-%d %H:%M:%S"))
    print("token present:", bool(token), "last4:", token[-4:] if token else "-")

    search_path = (
        "/search/repositories"
        "?q=language%3APython+stars%3A%3E50000"
        "&sort=stars&order=desc&per_page=3&page=1"
    )

    # ---- 作业一：无 token，5 个查询参数 ----
    print("[1] 无 token /search/repositories (5 params)")
    r1 = raw_request("GET", search_path, headers=[
        "Accept: application/vnd.github+json",
        "User-Agent: curl/8.7.1",
    ])
    d1 = json.loads(r1["body"])
    save("a1_search.json", {
        "kind": "unauth_search",
        "sent_at": r1["sent_at"],
        "request_text": r1["request_text"],
        "status_line": r1["status_line"],
        "response_headers": pick_headers(r1),
        "body_pretty": pretty_json(r1["body"]),
        "params": [
            {"name": "q", "value": "language:Python stars:>50000", "desc": "搜索关键词与限定符"},
            {"name": "sort", "value": "stars", "desc": "排序字段"},
            {"name": "order", "value": "desc", "desc": "排序方向"},
            {"name": "per_page", "value": "3", "desc": "每页返回条数"},
            {"name": "page", "value": "1", "desc": "页码"},
        ],
        "meta": {
            "total_count": d1.get("total_count"),
            "items": [
                {
                    "full_name": it["full_name"],
                    "stargazers_count": it["stargazers_count"],
                    "forks_count": it["forks_count"],
                    "language": it["language"],
                    "open_issues_count": it["open_issues_count"],
                    "description": it.get("description"),
                    "html_url": it["html_url"],
                    "updated_at": it["updated_at"],
                }
                for it in d1.get("items", [])
            ],
        },
    })

    # ---- 作业二：无 token 访问 /user，403 ----
    print("[2] 无 token /user (403)")
    r2 = raw_request("GET", "/user", headers=[
        "Accept: application/vnd.github+json",
        "User-Agent: curl/8.7.1",
    ])
    save("a2_user_403.json", {
        "kind": "unauth_user_403",
        "sent_at": r2["sent_at"],
        "request_text": r2["request_text"],
        "status_line": r2["status_line"],
        "response_headers": pick_headers(r2),
        "body_pretty": pretty_json(r2["body"]),
    })

    # ---- 作业二：带 token 访问 /user，200 ----
    print("[3] 带 token /user (200)")
    r3 = raw_request("GET", "/user", headers=[
        f"Authorization: Bearer {token}",
        "Accept: application/vnd.github+json",
        "User-Agent: curl/8.7.1",
    ])
    u = json.loads(r3["body"])
    save("a2_user_200.json", {
        "kind": "auth_user_200",
        "sent_at": r3["sent_at"],
        "request_text": r3["request_text"].replace(token, mask_auth(f"Bearer {token}").split(" ", 1)[1]),
        "request_text_raw_masked": True,
        "status_line": r3["status_line"],
        "response_headers": pick_headers(r3),
        "body_pretty": pretty_json(r3["body"]),
        "user": {k: u.get(k) for k in ("login", "id", "name", "public_repos", "followers", "following", "created_at")},
    })

    # ---- 作业二主请求：带 token 的 /user/repos，6 个参数 ----
    print("[4] 带 token /user/repos (6 params)")
    repos_path = (
        "/user/repos"
        "?visibility=public&affiliation=owner&sort=updated"
        "&direction=desc&per_page=5&page=1"
    )
    r4 = raw_request("GET", repos_path, headers=[
        f"Authorization: Bearer {token}",
        "Accept: application/vnd.github+json",
        "User-Agent: curl/8.7.1",
    ])
    repos = json.loads(r4["body"])
    save("a2_user_repos.json", {
        "kind": "auth_user_repos",
        "sent_at": r4["sent_at"],
        "request_text": r4["request_text"].replace(token, mask_auth(f"Bearer {token}").split(" ", 1)[1]),
        "status_line": r4["status_line"],
        "response_headers": pick_headers(r4),
        "body_pretty": pretty_json(r4["body"]),
        "params": [
            {"name": "visibility", "value": "public", "desc": "仅公开仓库"},
            {"name": "affiliation", "value": "owner", "desc": "归属关系"},
            {"name": "sort", "value": "updated", "desc": "排序字段"},
            {"name": "direction", "value": "desc", "desc": "排序方向"},
            {"name": "per_page", "value": "5", "desc": "每页条数"},
            {"name": "page", "value": "1", "desc": "页码"},
        ],
        "meta": [
            {
                "name": r["name"],
                "full_name": r["full_name"],
                "language": r["language"],
                "stargazers_count": r["stargazers_count"],
                "forks_count": r["forks_count"],
                "open_issues_count": r["open_issues_count"],
                "updated_at": r["updated_at"],
                "pushed_at": r["pushed_at"],
                "private": r["private"],
                "description": r.get("description"),
            }
            for r in repos
        ],
    })

    # ---- 配额对比：无 token vs 带 token ----
    print("[5] rate_limit 对比")
    rl_unauth_raw = raw_request("GET", "/rate_limit")
    rl_auth_raw = raw_request("GET", "/rate_limit", headers=[f"Authorization: Bearer {token}"])
    rl_unauth = json.loads(rl_unauth_raw["body"])
    rl_auth = json.loads(rl_auth_raw["body"])
    save("a2_ratelimit.json", {
        "kind": "ratelimit_compare",
        "sent_at": r4["sent_at"],
        "unauth": {
            "status_line": rl_unauth_raw["status_line"],
            "response_headers": pick_headers(rl_unauth_raw),
            "resources": rl_unauth.get("resources", {}),
        },
        "auth": {
            "status_line": rl_auth_raw["status_line"],
            "response_headers": pick_headers(rl_auth_raw),
            "resources": rl_auth.get("resources", {}),
        },
    })

    print("capture done")


if __name__ == "__main__":
    main()
