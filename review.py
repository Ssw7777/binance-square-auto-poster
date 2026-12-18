#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日复盘：统计过去 24 小时的帖子表现，列出低浏览清单（只报告，不删除）。

产出：
  review-YYYYMMDD.md   人看的复盘报告
  review.json          看板读的结构化结果
  avoid.json           低浏览币种名单（给发帖器参考，避免重复踩坑）

"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
POSTS = ROOT / "posts.jsonl"
STATS = ROOT / "stats.json"
REVIEW_JSON = ROOT / "review.json"
AVOID = ROOT / "avoid.json"
TZ = timezone(timedelta(hours=8))

VIEW_FLOOR = int(os.environ.get("SQ_VIEW_FLOOR", "50"))
AGE_HOURS = int(os.environ.get("SQ_REVIEW_AGE_H", "24"))


def load(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def main() -> None:
    now = datetime.now(TZ)
    posts = [json.loads(l) for l in POSTS.read_text(encoding="utf-8").splitlines() if l.strip()] if POSTS.exists() else []
    stats = load(STATS, {})

    rows = []
    for p in posts:
        try:
            ts = datetime.fromisoformat(p["ts"])
        except Exception:
            continue
        if now - ts > timedelta(hours=AGE_HOURS):
            continue
        pid = str(p.get("postId") or "")
        st = stats.get(pid) or {}
        rows.append({
            "ts": p["ts"], "acc": p.get("acc"), "type": p.get("type"), "coin": p.get("coin"),
            "text": p.get("text", ""), "postId": pid, "link": p.get("link"),
            "view": int(st.get("view", 0)), "like": int(st.get("like", 0)),
            "comment": int(st.get("comment", 0)), "fetched": bool(st),
        })
    rows.sort(key=lambda r: r["ts"])

    low = [r for r in rows if r["fetched"] and r["view"] < VIEW_FLOOR]
    good = [r for r in rows if r["fetched"] and r["view"] >= VIEW_FLOOR]

    by_acc: dict[str, dict] = {}
    for r in rows:
        a = by_acc.setdefault(r["acc"], {"n": 0, "views": []})
        a["n"] += 1
        if r["fetched"]:
            a["views"].append(r["view"])

    # 低浏览币种进 avoid（同一个币反复发会继续低）
    avoid = load(AVOID, {})
    today = now.strftime("%Y-%m-%d")
    avoid.setdefault(today, {})
    for r in low:
        avoid[today][r["coin"]] = r["view"]
    AVOID.write_text(json.dumps(avoid, ensure_ascii=False, indent=2), encoding="utf-8")

    result = {
        "date": today,
        "generatedAt": now.isoformat(timespec="seconds"),
        "count": len(rows),
        "floor": VIEW_FLOOR,
        "low": low,
        "good": good,
        "byAccount": by_acc,
    }

    REVIEW_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    md = [f"# 复盘 {today}", ""]
    md.append(f"过去 {AGE_HOURS} 小时共 {len(rows)} 条；≥{VIEW_FLOOR} 浏览 {len(good)} 条，<{VIEW_FLOOR} 浏览 {len(low)} 条。")
    md.append("")
    md.append("| 时间 | 账号 | 类型 | 币 | 浏览 | 点赞 | 链接 |")
    md.append("|---|---|---|---|---|---|---|")
    for r in rows:
        md.append(f"| {r['ts'][5:16]} | {r['acc']} | {r['type']} | {r['coin']} | {r['view']} | {r['like']} | {r['link'] or ''} |")
    md.append("")
    md.append("## 各账号平均浏览")
    for acc, a in by_acc.items():
        avg = sum(a["views"]) / len(a["views"]) if a["views"] else 0
        md.append(f"- {acc}: {a['n']} 条，平均 {avg:.0f}")
    md.append("")
    md.append("## 低浏览（<{} 浏览，仅报告，不删除）".format(VIEW_FLOOR))
    for r in low:
        md.append(f"- [{r['coin']} {r['view']} 浏览]({r['link']}) — {r['acc']} {r['ts'][5:16]}")
    (ROOT / f"review-{now.strftime('%Y%m%d')}.md").write_text("\n".join(md), encoding="utf-8")

    print(f"复盘完成：{len(rows)} 条，低浏览 {len(low)} 条，报告 review-{now.strftime('%Y%m%d')}.md")


if __name__ == "__main__":
    main()
