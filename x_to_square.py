#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""X (@your_account) → 币安广场 搬运器

读取你自己的 X 账号新推文，过滤敏感词后发到币安广场（复用官方 square-post 技能）。

依赖 ~/square-auto/x-creds.env（600）：
  X_BEARER_TOKEN=...        # X App 的 Bearer Token，只要读权限就够

可选：
  X_SOURCE_USER=your_account    # 源账号（不带 @）
  X2SQ_TARGET=acct1         # 发到哪个广场号：acct1 / acct2 / acct3
  X2SQ_CAP=5                # 每天最多搬几条
  X2SQ_MAX_RESULTS=5        # 每次拉多少条时间线

用法：
  x_to_square.py dry        只打印将要搬运的内容，不发布
  x_to_square.py run        真正发布
"""
from __future__ import annotations

import json
import os
import shutil
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKILL = Path(os.environ.get("SQUARE_SKILL_DIR", str(Path.home() / "agent-skills" / "square-post")))
NODE = os.environ.get("SQUARE_NODE_BIN") or shutil.which("node") or "/usr/bin/node"
POSTS = ROOT / "posts.jsonl"
STATE = ROOT / "x-state.json"
CREDS = ROOT / "x-creds.env"
BLOCKLIST = ROOT / "x-blocklist.txt"
LOG = ROOT / "x-to-square.log"
API = "https://api.x.com/2"
TZ = timezone(timedelta(hours=8))

SRC = os.environ.get("X_SOURCE_USER", "your_account")
TARGET = os.environ.get("X2SQ_TARGET", "acct1")
CAP = int(os.environ.get("X2SQ_CAP", "5"))
MAX_RESULTS = int(os.environ.get("X2SQ_MAX_RESULTS", "5"))


def log(msg: str) -> None:
    line = f"[{datetime.now(TZ):%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_env(p: Path) -> dict[str, str]:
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


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(p: Path, obj) -> None:
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def blocklist() -> list[str]:
    if not BLOCKLIST.exists():
        return []
    return [w.strip() for w in BLOCKLIST.read_text(encoding="utf-8").splitlines() if w.strip()]


def x_get(path: str, token: str) -> dict:
    req = urllib.request.Request(API + path)
    req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def clean_text(tw: dict) -> str:
    text = str(tw.get("text") or "")
    for u in ((tw.get("entities") or {}).get("urls") or []):
        short = u.get("url")
        full = u.get("expanded_url") or short
        if short and full:
            text = text.replace(short, full)
    # 去掉开头连续的 @mention（转帖/回复残留）
    text = re.sub(r"^(?:@\w+\s+)+", "", text.strip())
    return text.strip()


def post_square(key: str, text: str) -> tuple[bool, str]:
    env = os.environ.copy()
    env["BINANCE_SQUARE_OPENAPI_KEY"] = key
    try:
        p = subprocess.run(
            [NODE, "scripts/post-text.mjs", "--text", text],
            cwd=str(SKILL), env=env, capture_output=True, text=True, timeout=180,
        )
    except subprocess.TimeoutExpired:
        return False, "timeout"
    out = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
    return (p.returncode == 0 and "Success" in out), out[:600]


def record(tweet: dict, text: str, raw: str, target: str) -> None:
    m = re.search(r"ID:\s*(\d+)", raw)
    link = re.search(r"Link:\s*(\S+)", raw)
    coins = re.findall(r"\$([A-Za-z][A-Za-z0-9]{1,9})", text)
    entry = {
        "ts": datetime.now(TZ).isoformat(timespec="seconds"),
        "acc": target,
        "coin": coins[0].upper() if coins else "X",
        "text": text,
        "postId": m.group(1) if m else None,
        "link": link.group(1) if link else None,
        "src": "x",
        "srcId": tweet.get("id"),
        "srcUrl": f"https://x.com/{SRC}/status/{tweet.get('id')}",
    }
    try:
        with POSTS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main(dry: bool) -> None:
    creds = load_env(CREDS)
    token = creds.get("X_BEARER_TOKEN")
    keys = load_env(ROOT / "keys.env")
    if TARGET not in keys:
        log(f"目标账号 {TARGET} 不在 keys.env 里，可选：{list(keys)}")
        return
    if not token and not dry:
        log("缺少 x-creds.env 里的 X_BEARER_TOKEN，无法读取 X")
        return

    st = load_json(STATE, {"seen": [], "counts": {}, "last": None})
    seen = set(st.get("seen", []))
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    used = int((st.get("counts") or {}).get(today, 0))

    if dry:
        log(f"[dry] 源账号 @{SRC}，目标 {TARGET}，今日已搬 {used}/{CAP}")
        if not token:
            log("没有 Bearer Token，这里只能显示逻辑，无法真的拉推文")
            return

    try:
        u = x_get(f"/users/by/username/{urllib.parse.quote(SRC)}", token or "")
        uid = (u.get("data") or {}).get("id")
        if not uid:
            log(f"查不到账号 @{SRC}：{u}")
            return
        q = f"/users/{uid}/tweets?max_results={MAX_RESULTS}&exclude=retweets,replies&tweet.fields=created_at,entities"
        data = x_get(q, token or "")
    except urllib.error.HTTPError as e:
        log(f"X API 失败 HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")
        return
    except Exception as e:  # noqa: BLE001
        log(f"X API 异常：{e!r}")
        return

    tweets = data.get("data") or []
    log(f"拉到 {len(tweets)} 条，其中新推文 {sum(1 for t in tweets if t.get('id') not in seen)} 条")

    banned = blocklist()
    sent = 0
    for tw in reversed(tweets):          # 从旧到新，保持时间顺序
        tid = str(tw.get("id"))
        if tid in seen:
            continue
        text = clean_text(tw)
        if not text:
            seen.add(tid)
            continue
        hits = [w for w in banned if w in text]
        if hits:
            log(f"跳过（敏感词 {hits}）：{tid}")
            seen.add(tid)
            continue
        if used >= CAP:
            log(f"已达今日上限 {CAP}，其余明天再搬")
            break
        if dry:
            log(f"[dry] {tid} 长度={len(text)}")
            print("-" * 60)
            print(text)
            print()
            seen.add(tid)
            continue
        ok, info = post_square(keys[TARGET], text)
        if ok:
            record(tw, text, info, TARGET)
            used += 1
            sent += 1
            seen.add(tid)
            log(f"已搬：{tid} → 广场（今日 {used}/{CAP}）")
        else:
            log(f"搬运失败：{tid} → {info}")
            time.sleep(2)
        time.sleep(4)

    if not dry:
        st["seen"] = list(seen)[-500:]
        st.setdefault("counts", {})[today] = used
        st["last"] = datetime.now(TZ).isoformat(timespec="seconds")
        save_json(STATE, st)
        log(f"完成：本轮搬 {sent} 条，今日 {used}/{CAP}")


if __name__ == "__main__":
    main(dry=(len(sys.argv) > 1 and sys.argv[1] == "dry"))
