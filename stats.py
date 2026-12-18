#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取广场帖子的数据（浏览/点赞/评论/转发/收藏）

数据源：广场内部接口 /bapi/composite/v3/friendly/pgc/special/content/detail/{id}
（公开只读，无需登录；失败就跳过，不影响发帖）

用法：
  stats.py            增量刷新（默认 30 分钟内抓过的不再抓）
  stats.py --force    全部重抓
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(os.environ.get("SQUARE_AUTO_ROOT", str(Path(__file__).resolve().parent)))
POSTS = ROOT / "posts.jsonl"
STATS = ROOT / "stats.json"
LOG = ROOT / "stats.log"
API = "https://www.binance.com/bapi/composite/v3/friendly/pgc/special/content/detail/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
TZ = timezone(timedelta(hours=8))
MIN_AGE = int(os.environ.get("SQ_STATS_MIN_AGE", "1800"))


def log(msg: str) -> None:
    line = f"[{datetime.now(TZ):%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(p: Path, obj) -> None:
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def fetch(pid: str) -> dict | None:
    req = urllib.request.Request(API + str(pid))
    req.add_header("User-Agent", UA)
    req.add_header("accept", "application/json")
    req.add_header("clienttype", "web")
    req.add_header("lang", "zh-CN")
    req.add_header("origin", "https://www.binance.com")
    req.add_header("referer", f"https://www.binance.com/zh-CN/square/post/{pid}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode())
    except Exception as e:  # noqa: BLE001
        return None
    data = d.get("data") or {}
    if not data.get("id"):
        return None
    return {
        "view": int(data.get("viewCount") or 0),
        "like": int(data.get("likeCount") or 0),
        "comment": int(data.get("commentCount") or 0),
        "share": int(data.get("shareCount") or 0),
        "bookmark": int(data.get("bookmarkCount") or 0),
        "at": datetime.now(TZ).isoformat(timespec="seconds"),
    }


def main(force: bool = False) -> None:
    rows = []
    if POSTS.exists():
        for line in POSTS.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    ids = [str(r.get("postId")) for r in rows if r.get("postId")]
    if not ids:
        log("还没有带 postId 的记录")
        return

    stats = load_json(STATS, {})
    now = time.time()
    updated = 0
    for pid in dict.fromkeys(ids):
        old = stats.get(pid)
        if not force and old:
            try:
                age = now - datetime.fromisoformat(old["at"]).timestamp()
            except Exception:
                age = 1e9
            if age < MIN_AGE:
                continue
        got = fetch(pid)
        if got:
            stats[pid] = got
            updated += 1
        time.sleep(0.8)

    save_json(STATS, stats)
    total_view = sum(v.get("view", 0) for v in stats.values())
    log(f"刷新 {updated}/{len(dict.fromkeys(ids))} 条，累计浏览 {total_view}")


if __name__ == "__main__":
    main(force="--force" in sys.argv)
