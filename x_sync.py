#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把广场已发布内容同步到 X（Twitter）— OAuth 1.0a 用户上下文，纯标准库。

依赖 ~/square-auto/x-credentials.env（600）：
  X_API_KEY=...
  X_API_SECRET=...
  X_ACCESS_TOKEN=...
  X_ACCESS_TOKEN_SECRET=...

行为：
  - 只同步 posts.jsonl 里 x 为 null 的条目，成功后回写 tweet id
  - 命中敏感词表（x-blocklist.txt）的条目跳过，并标记 x="skipped"
  - 超长按 X 的加权长度（中文算 2）截断，末尾加 …
  - 默认每天最多 SQ_X_CAP=15 条，避免把免费额度打爆

用法：
  x_sync.py dry     只打印将要发的内容和长度，不调 API
  x_sync.py run     真发
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import random
import string
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
POSTS = ROOT / "posts.jsonl"
BLOCKLIST = ROOT / "x-blocklist.txt"
CREDS = ROOT / "x-credentials.env"
STATE = ROOT / "x-state.json"
LOG = ROOT / "x-sync.log"
API = "https://api.x.com/2/tweets"
TZ = timezone(timedelta(hours=8))

CAP = int(os.environ.get("SQ_X_CAP", "15"))
MAX_WEIGHT = int(os.environ.get("SQ_X_MAX_WEIGHT", "276"))

DEFAULT_BLOCK = """私信
加V
带单
稳赚
保本
返佣
邀请码
推荐码
内推
撸毛
白嫖
内幕
财富自由
暴富
加微信
扫码进群
""" 


def log(msg: str) -> None:
    line = f"[{datetime.now(TZ):%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_env_file(p: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not p.exists():
        return out
    for raw in p.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if not raw or raw.startswith("#") or "=" not in raw:
            continue
        k, v = raw.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def blocklist() -> list[str]:
    if not BLOCKLIST.exists():
        BLOCKLIST.write_text(DEFAULT_BLOCK, encoding="utf-8")
    return [w.strip() for w in BLOCKLIST.read_text(encoding="utf-8").splitlines() if w.strip()]


def weighted_len(s: str) -> int:
    """X 的 weighted length：CJK 算 2，其余算 1，URL 算 23。"""
    total = 0
    i = 0
    while i < len(s):
        ch = s[i]
        if s.startswith("http://", i) or s.startswith("https://", i):
            j = i
            while j < len(s) and not s[j].isspace():
                j += 1
            total += 23
            i = j
            continue
        o = ord(ch)
        if 0x1100 <= o <= 0x115F or 0x2E80 <= o <= 0xA4CF or 0xAC00 <= o <= 0xD7A3 or 0xF900 <= o <= 0xFAFF or 0xFE30 <= o <= 0xFE6F or 0xFF00 <= o <= 0xFF60 or 0xFFE0 <= o <= 0xFFE6:
            total += 2
        else:
            total += 1
        i += 1
    return total


def truncate(s: str, limit: int = MAX_WEIGHT) -> str:
    if weighted_len(s) <= limit:
        return s
    out = ""
    for ch in s:
        if weighted_len(out + ch + "…") > limit:
            break
        out += ch
    return out.rstrip() + "…"


def pct(s: str) -> str:
    return urllib.parse.quote(str(s), safe="~")


def oauth_header(method: str, url: str, creds: dict[str, str]) -> str:
    oauth = {
        "oauth_consumer_key": creds["X_API_KEY"],
        "oauth_nonce": "".join(random.choices(string.ascii_letters + string.digits, k=32)),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_token": creds["X_ACCESS_TOKEN"],
        "oauth_version": "1.0",
    }
    param_str = "&".join(f"{pct(k)}={pct(v)}" for k, v in sorted(oauth.items()))
    base = "&".join([method.upper(), pct(url), pct(param_str)])
    key = "&".join([pct(creds["X_API_SECRET"]), pct(creds["X_ACCESS_TOKEN_SECRET"])])
    sig = base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    oauth["oauth_signature"] = sig
    header = ", ".join(f'{pct(k)}="{pct(v)}"' for k, v in sorted(oauth.items()))
    return "OAuth " + header


def tweet(text: str, creds: dict[str, str]) -> tuple[bool, str]:
    body = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(API, data=body, method="POST")
    req.add_header("Authorization", oauth_header("POST", API, creds))
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
            return True, json.dumps(data, ensure_ascii=False)[:300]
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"
    except Exception as e:  # noqa: BLE001
        return False, repr(e)


def load_rows() -> list[dict]:
    if not POSTS.exists():
        return []
    rows = []
    for line in POSTS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            continue
    return rows


def save_rows(rows: list[dict]) -> None:
    tmp = POSTS.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    tmp.replace(POSTS)


def main(dry: bool) -> None:
    creds = load_env_file(CREDS)
    rows = load_rows()
    pending = [r for r in rows if r.get("x") is None]
    log(f"待同步 {len(pending)} 条 / 总计 {len(rows)} 条")
    if not pending:
        return
    if not creds and not dry:
        log("缺少 x-credentials.env，无法调用 X API")
        return

    banned = blocklist()
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    st = {}
    if STATE.exists():
        try:
            st = json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            st = {}
    used = st.get("counts", {}).get(today, 0)

    sent = 0
    for r in pending:
        text = r.get("text") or ""
        hits = [w for w in banned if w in text]
        if hits:
            log(f"跳过（敏感词 {hits}）：{r.get('coin')} {r.get('ts')}")
            r["x"] = "skipped"
            continue
        if used >= CAP:
            log(f"已达今日上限 {CAP}")
            break
        out = truncate(text)
        if dry:
            log(f"[dry] {r.get('coin')} weight={weighted_len(out)}")
            print("-" * 60)
            print(out)
            print()
            continue
        ok, info = tweet(out, creds)
        if ok:
            r["x"] = info
            used += 1
            sent += 1
            log(f"已发 X：{r.get('coin')} → {info[:80]}")
        else:
            log(f"发 X 失败：{r.get('coin')} → {info}")
            time.sleep(2)
        time.sleep(3)

    if not dry:
        save_rows(rows)
        st.setdefault("counts", {})[today] = used
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"完成：本轮发出 {sent} 条，今日累计 {used}/{CAP}")


if __name__ == "__main__":
    main(dry=(len(sys.argv) > 1 and sys.argv[1] == "dry"))
