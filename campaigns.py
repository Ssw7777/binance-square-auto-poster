#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""监测币安广场相关的创作活动 / 奖励公告

每天跑一次，抓公告接口（4 个分类），筛出和广场、创作者、内容挖矿、活动有关的标题。
结果写 campaigns.json + campaigns.log，新的会打印出来。

用法：
  campaigns.py          增量（只报没见过的）
  campaigns.py --list   列出最近 10 条
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEEN = ROOT / "campaigns.json"
LOG = ROOT / "campaigns.log"
TZ = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"

CATALOGS = [48, 49, 93, 161, 128]
KW = re.compile(
    r"(binance square|square|write to earn|content mining|creator|创作|广场|内容挖矿|"
    r"creatorpad|kol introduction|livestream|live stream|go live|直播|content campaign)",
    re.I,
)


def _get(url: str, timeout: int = 15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch() -> list[dict]:
    out: list[dict] = []
    for cid in CATALOGS:
        try:
            url = (f"https://www.binance.com/bapi/composite/v1/public/cms/article/"
                   f"catalog/list/query?catalogId={cid}&pageNo=1&pageSize=50")
            data = json.loads(_get(url).decode("utf-8", "replace"))
        except Exception:
            continue
        for a in ((data.get("data") or {}).get("articles") or []):
            title = str(a.get("title") or "").strip()
            code = str(a.get("code") or "")
            if not title or not code:
                continue
            if not KW.search(title):
                continue
            out.append({
                "id": str(a.get("id") or code),
                "code": code,
                "title": title,
                "catalog": cid,
                "link": f"https://www.binance.com/zh-CN/support/announcement/detail/{code}",
            })
    # 去重
    uniq, seen = [], set()
    for it in out:
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        uniq.append(it)
    return uniq


def main(list_only: bool = False) -> None:
    seen: dict = {}
    try:
        seen = json.loads(SEEN.read_text(encoding="utf-8"))
    except Exception:
        seen = {}

    items = fetch()
    new = [it for it in items if it["id"] not in seen]
    now = datetime.now(TZ).isoformat(timespec="seconds")
    for it in new:
        seen[it["id"]] = {**it, "firstSeen": now}

    if new:
        SEEN.write_text(json.dumps(seen, ensure_ascii=False, indent=2), encoding="utf-8")
        with LOG.open("a", encoding="utf-8") as f:
            for it in new:
                line = f"[{now}] NEW [{it['catalog']}] {it['title']}  {it['link']}"
                print(line, flush=True)
                f.write(line + "\n")
        if len(seen) > 400:
            seen = dict(list(seen.items())[-400:])
            SEEN.write_text(json.dumps(seen, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        print(f"没有新活动（当前匹配 {len(items)} 条）")

    if list_only or new:
        print(f"\n===== 最近匹配到的活动（最多 10 条） =====")
        for it in sorted(seen.values(), key=lambda x: x.get("firstSeen", ""), reverse=True)[:10]:
            print(f"- [{it.get('catalog')}] {it['title']}\n  {it['link']}")


if __name__ == "__main__":
    main(list_only="--list" in sys.argv)
