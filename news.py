#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓加密新闻标题，给发帖器当素材（只取标题+一句话摘要，不搬正文）

来源：
  - 币安公告（官方接口）
  - Cointelegraph / Decrypt / The Block（RSS）

去重：news-seen.json 记住最近 300 条标题
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEEN = ROOT / "news-seen.json"
TZ = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"

RSS_FEEDS = [
    ("Cointelegraph", "https://cointelegraph.com/rss"),
    ("Decrypt", "https://decrypt.co/feed"),
    ("TheBlock", "https://www.theblock.co/rss.xml"),
]
BINANCE_API = ("Binance公告",
               "https://www.binance.com/bapi/composite/v1/public/cms/article/catalog/list/query"
               "?catalogId=48&pageNo=1&pageSize=10")


def _get(url: str, timeout: int = 12) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    s = s.replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", s).strip()


def _rss(source: str, url: str) -> list[dict]:
    out = []
    try:
        root = ET.fromstring(_get(url))
    except Exception:
        return out
    for item in root.iter("item"):
        title = _clean(item.findtext("title") or "")
        desc = _clean(item.findtext("description") or "")
        link = (item.findtext("link") or "").strip()
        if not title:
            continue
        out.append({"source": source, "title": title[:160], "summary": desc[:200], "link": link})
    return out


def _binance() -> list[dict]:
    out = []
    try:
        data = json.loads(_get(BINANCE_API).decode("utf-8", "replace"))
    except Exception:
        return out

    def walk(node):
        if isinstance(node, dict):
            title = node.get("title")
            code = node.get("code") or node.get("id")
            if isinstance(title, str) and title and code:
                out.append({
                    "source": "Binance公告",
                    "title": _clean(title)[:160],
                    "summary": _clean(node.get("summary") or node.get("brief") or "")[:200],
                    "link": f"https://www.binance.com/zh-CN/support/announcement/{code}",
                })
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return out


CRYPTO_KW = ("bitcoin", "btc", "eth", "ethereum", "crypto", "blockchain", "stablecoin",
             "defi", "etf", "sec", "cftc", "exchange", "binance", "token", "altcoin",
             "web3", "regulation", "halving", "wallet", "solana", "xrp", "mining", "nft")


def _relevant(it: dict) -> bool:
    blob = (it.get("title", "") + " " + it.get("summary", "")).lower()
    return any(k in blob for k in CRYPTO_KW)


def fetch(limit: int = 6, fresh_only: bool = True) -> list[dict]:
    items: list[dict] = []
    items += _binance()
    for name, url in RSS_FEEDS:
        items += _rss(name, url)

    seen = {}
    try:
        seen = json.loads(SEEN.read_text(encoding="utf-8"))
    except Exception:
        seen = {}

    out, added = [], {}
    for it in items:
        key = hashlib.md5(it["title"].encode("utf-8")).hexdigest()[:12]
        if not _relevant(it):
            continue
        if fresh_only and key in seen:
            continue
        added[key] = time_now = int(datetime.now(TZ).timestamp())
        out.append(it)
        if len(out) >= limit:
            break

    if added:
        seen.update(added)
        # 只保留最近 300 条
        keep = dict(list(seen.items())[-300:])
        SEEN.write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
    return out


if __name__ == "__main__":
    for it in fetch(8, fresh_only=False):
        print(f"[{it['source']}] {it['title']}")
        if it["summary"]:
            print(f"    {it['summary'][:80]}")
