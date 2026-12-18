#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""广场发帖记录（按人分色 · 每人一栏数据）

- 三个号用不同淡色底区分
- 顶部三列：每人的条数 / 今日浏览 / 平均浏览
- 时间加粗放大
"""
from __future__ import annotations

import html
import json
import os
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(os.environ.get("SQUARE_AUTO_ROOT", str(Path(__file__).resolve().parent)))
POSTS = ROOT / "posts.jsonl"
STATE = ROOT / "state.json"
STATS = ROOT / "stats.json"
PORT = int(os.environ.get("SQUARE_DASH_PORT", "8103"))
TZ = timezone(timedelta(hours=8))
PAGE_SIZE = int(os.environ.get("SQUARE_DASH_PAGE", "10"))

LABEL = {"acct1": "账号1", "acct2": "账号2", "acct3": "账号3"}
KIND = {
    "analysis": "分析", "data": "数据", "opinion": "观点",
    "meme": "段子", "question": "提问", "模板": "模板",
}
ORDER = ["acct1", "acct2", "acct3"]


def load_posts() -> list[dict]:
    if not POSTS.exists():
        return []
    rows: list[dict] = []
    try:
        for line in POSTS.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    except Exception:
        return []
    rows.sort(key=lambda r: r.get("ts") or "", reverse=True)
    return rows


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def fmt_dt(ts: str) -> tuple[str, str]:
    """返回 (日期, 时间) 两段，页面上分两行显示。"""
    try:
        dt = datetime.fromisoformat(str(ts))
        return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M:%S")
    except Exception:
        s = str(ts).replace("T", " ")
        return s[:10], s[11:19]


CSS = """
*{box-sizing:border-box}
html,body{margin:0}
body{background:#fff;color:#20231f;
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
  font-size:14px;line-height:1.7;-webkit-font-smoothing:antialiased}
.wrap{width:100%;padding:16px 24px 52px}
.topbar{display:flex;align-items:center;justify-content:space-between;gap:14px;
  border-bottom:1px solid #e6e7e3;padding-bottom:10px;margin-bottom:12px;flex-wrap:wrap}
h1{font-size:18px;font-weight:720;margin:0;letter-spacing:-.2px}
.hint{color:#676f67;font-size:12px}
.acctbar{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-bottom:12px}
.acct{border:1px solid #e6e7e3;border-radius:10px;padding:9px 13px}
.acct.acct1{background:#fdf6f4;border-color:#f0ded7}
.acct.acct2{background:#f4f9f5;border-color:#dbe9dd}
.acct.acct3{background:#f5f8fd;border-color:#dfe6f4}
.acct .nm{font-size:13px;font-weight:700}
.acct .row2{display:flex;gap:16px;margin-top:3px;font-size:11.5px;color:#676f67;flex-wrap:wrap}
.acct .row2 b{display:block;color:#20231f;font-size:15px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.25}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;align-items:center}
.chip{border:1px solid #e6e7e3;border-radius:999px;padding:3px 12px;font-size:12px;color:#676f67;text-decoration:none;background:#fff;white-space:nowrap}
.chip.on{background:#fbf3f0;border-color:#d4654a;color:#b55038;font-weight:600}
.sum{color:#676f67;font-size:12px;margin-left:auto;font-variant-numeric:tabular-nums}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;align-items:start}
.col{display:flex;flex-direction:column;gap:10px;min-width:0}
.row{border:1px solid #e6e7e3;border-radius:10px;padding:8px 12px;display:flex;flex-direction:column;
  border-left-width:3px}
.row.acct1{background:#fdf6f4;border-color:#f0ded7;border-left-color:#d4654a}
.row.acct2{background:#f4f9f5;border-color:#dbe9dd;border-left-color:#4f8a5c}
.row.acct3{background:#f5f8fd;border-color:#dfe6f4;border-left-color:#5578b8}
.meta{display:flex;align-items:center;gap:7px;flex-wrap:wrap;color:#676f67;font-size:12px;margin-bottom:6px}
.who{font-weight:700;color:#20231f}
.tag{border:1px solid rgba(0,0,0,.08);border-radius:999px;padding:0 8px;font-size:11px;color:#676f67;background:rgba(255,255,255,.7)}
.tag.coin{color:#b55038;background:#fff;border-color:#f0ddd6;font-weight:600}
.time{display:flex;flex-direction:column;line-height:1.2;color:#3a423a;font-variant-numeric:tabular-nums;white-space:nowrap;text-align:right}
.time .d{font-size:11px;color:#6b736b;font-weight:600}
.time .t{font-size:15px;font-weight:800;letter-spacing:-.2px}
.views{margin-left:auto;font-size:12.5px;color:#4b544b;font-variant-numeric:tabular-nums;white-space:nowrap;font-weight:600}
.body{white-space:pre-wrap;word-break:break-word;flex:1;color:#262b26;font-size:13px;line-height:1.6}
.acts{margin-top:6px;font-size:12px}
.acts a{color:#b55038;text-decoration:none}
.acts a:hover{text-decoration:underline}
.pager{display:flex;align-items:center;gap:8px;margin-top:16px;font-size:12px;color:#676f67;flex-wrap:wrap}
.pager a,.pager span.cur{border:1px solid #e6e7e3;border-radius:8px;padding:3px 10px;text-decoration:none;color:#20231f}
.pager span.cur{background:#fbf3f0;border-color:#d4654a;color:#b55038;font-weight:600}
.pager .off{opacity:.35;pointer-events:none}
.empty{color:#676f67;text-align:center;padding:48px 0;border:1px dashed #e6e7e3;border-radius:12px;grid-column:1/-1}
"""


def page_html(posts: list[dict], st: dict, stats: dict, page: int, acc: str) -> str:
    filtered = [p for p in posts if acc == "all" or p.get("acc") == acc]
    total = len(filtered)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(1, page), pages)
    chunk = filtered[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]

    def sv(p: dict) -> dict:
        return stats.get(str(p.get("postId") or "")) or {}

    today = datetime.now(TZ).strftime("%Y-%m-%d")
    counts = (st.get("counts") or {}).get(today, {})

    # 每人一栏：条数 / 今日浏览 / 总浏览 / 平均浏览
    per: dict[str, dict] = {}
    for a in ORDER:
        rows = [p for p in posts if p.get("acc") == a]
        views = [sv(p).get("view", 0) for p in rows if sv(p)]
        today_views = sum(sv(p).get("view", 0) for p in rows if str(p.get("ts", "")).startswith(today))
        per[a] = {
            "n": len(rows),
            "today": counts.get(a, 0),
            "view": sum(views),
            "avg": int(sum(views) / len(views)) if views else 0,
            "today_view": today_views,
        }

    acct_html = "".join(
        f"""<div class="acct {a}">
  <div class="nm">{LABEL[a]}</div>
  <div class="row2">
    <span><b>{per[a]['today']}</b>今日已发</span>
    <span><b>{per[a]['today_view']:,}</b>今日浏览</span>
    <span><b>{per[a]['view']:,}</b>总浏览</span>
    <span><b>{per[a]['avg']:,}</b>平均</span>
  </div>
</div>"""
        for a in ORDER
    )

    all_views = [sv(p).get("view", 0) for p in filtered if sv(p)]
    sum_view = sum(all_views)
    sum_avg = int(sum(all_views) / len(all_views)) if all_views else 0

    chips = [("all", "全部", len(posts))] + [(k, LABEL[k], per[k]["n"]) for k in ORDER]
    chips_html = "".join(
        f'<a class="chip{" on" if acc == k else ""}" href="/square/?acc={k}&page=1">{name} {n}</a>'
        for k, name, n in chips
    )

    rows = []
    for p in chunk:
        a = p.get("acc") if p.get("acc") in LABEL else "acct1"
        s = sv(p)
        raw_kind = str(p.get("type") or "").strip()
        kind = KIND.get(raw_kind, "" if raw_kind in ("None", "post") else raw_kind[:8])
        kind_tag = f'<span class="tag">{html.escape(kind)}</span>' if kind else ""
        c = str(p.get("coin", "") or "")
        coin_tag = '<span class="tag coin">新闻</span>' if c == "NEWS" else f'<span class="tag coin">${html.escape(c)}</span>'
        acts = []
        if p.get("link"):
            acts.append(f'<a href="{html.escape(p["link"])}" target="_blank" rel="noreferrer">打开原帖 ↗</a>')
        if p.get("srcUrl"):
            acts.append(f'<a href="{html.escape(p["srcUrl"])}" target="_blank" rel="noreferrer">X 原推 ↗</a>')
        rows.append(f"""<div class="row {a}">
  <div class="meta">
    <span class="who">{html.escape(LABEL.get(a, a))}</span>
    {kind_tag}
    {coin_tag}
    <span class="views">👁 {s.get("view", 0)} · ❤ {s.get("like", 0)} · 💬 {s.get("comment", 0)}</span>
    <span class="time"><span class="d">{html.escape(fmt_dt(p.get("ts", ""))[0])}</span><span class="t">{html.escape(fmt_dt(p.get("ts", ""))[1])}</span></span>
  </div>
  <div class="body">{html.escape(str(p.get("text", "")))}</div>
  <div class="acts">{" · ".join(acts)}</div>
</div>""")



    if rows:
        body = (f'<div class="col">{"".join(rows[:5])}</div>'
                f'<div class="col">{"".join(rows[5:10])}</div>')
    else:
        body = '<div class="empty">还没有记录。</div>'

    def pager() -> str:
        prev = f'<a href="/square/?acc={acc}&page={page-1}">← 上一页</a>' if page > 1 else '<span class="off">← 上一页</span>'
        nxt = f'<a href="/square/?acc={acc}&page={page+1}">下一页 →</a>' if page < pages else '<span class="off">下一页 →</span>'
        nums = " ".join(
            f'<a href="/square/?acc={acc}&page={i}">{i}</a>' if i != page else f'<span class="cur">{i}</span>'
            for i in range(max(1, page - 2), min(pages, page + 2) + 1)
        )
        return f'<div class="pager">{prev} {nums} {nxt} <span>共 {total} 条 · 第 {page}/{pages} 页</span></div>'

    return f"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>广场发帖记录</title>
<style>{CSS}</style><link rel="stylesheet" href="/workspace-fonts/fonts.css?v=glass1" data-dashboard-glass="square">
</head>
<body><div class="wrap">
<div class="topbar">
  <h1>广场发帖记录</h1>
  <div class="hint">每号每天 12 条 · 数据更新 {datetime.now(TZ):%H:%M}</div>
</div>
<div class="acctbar">{acct_html}</div>
<div class="chips">{chips_html}<span class="sum">当前筛选：{total} 条 · 总浏览 {sum_view:,} · 平均 {sum_avg:,}</span></div>
<div class="grid">
{body}
</div>
{pager()}
</div></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        raw_page = (qs.get("page") or ["1"])[0]
        page = int(raw_page) if raw_page.isdigit() else 1
        acc = (qs.get("acc") or ["all"])[0]
        if acc not in LABEL:
            acc = "all"
        posts = load_posts()
        stats = _load(STATS)
        if u.path in ("/data.json", "/square/data.json"):
            payload = json.dumps({"posts": posts[:200], "stats": stats}, ensure_ascii=False).encode("utf-8")
            return self._send(200, payload, "application/json; charset=utf-8")
        return self._send(200, page_html(posts, _load(STATE), stats, page, acc).encode("utf-8"),
                          "text/html; charset=utf-8")

    def log_message(self, fmt: str, *args) -> None:
        return


if __name__ == "__main__":
    print(f"square-dash listening on 127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
