#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 DeepSeek 按实时行情写广场文案（13 种格式轮换 · 长度与数据密度都浮动）

核心思路：
  - 不是每篇都堆数据，也不是每篇都写满
  - 13 种格式轮换：观点流 / 段子 / 单点数据 / 双数据对比 / 提问互动 / 盘面复盘 /
    清单式 / 场景切入 / 时间线 / 自问自答 / 短句金句 / 反着看 / 新闻点评
  - 每种格式有自己的字数区间和数据预算，由批量提示词逐格指定
  - 每条正文都会保留至少一个 $币种 标签，读者可以点击进入交易页面
"""
from __future__ import annotations

import json
import os
import random
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CREDS = ROOT / "llm.env"
URL = "https://api.deepseek.com/chat/completions"
MODEL = os.environ.get("SQ_LLM_MODEL", "deepseek-chat")

STYLE_DESC = {
    "data": "偏冷静，喜欢用成交额和排名说话，不喊单，偶尔带一句吐槽。",
    "casual": "像跟朋友聊天，句子短，爱自嘲，会问问题，偶尔扯点生活。",
    "review": "像收盘复盘，先讲盘面再挑一个点细说，语气沉稳，不说死。",
}

# (名称, 说明, (最短, 最长) 字, 允许数字个数)
FORMATS = [
    ("观点流", "只给判断，最多一个数字，不铺陈", (140, 220), 1),
    ("段子", "吐槽或自嘲，可以不带币、不带数字", (80, 150), 0),
    ("单点数据", "只讲一个数字背后的意思，别复述行情", (140, 210), 1),
    ("双数据对比", "两个数字互相印证或矛盾", (180, 270), 2),
    ("提问互动", "抛一个真问题给群里，别自问自答", (110, 180), 1),
    ("盘面复盘", "先讲大盘温度，再落一个具体的点", (220, 300), 2),
    ("清单式", "拆成两三条短观察，一条一个意思", (160, 240), 2),
    ("场景切入", "从一个具体的时间、地点或动作写起，禁止用「有人说/刷到」开头", (170, 260), 1),
    ("时间线", "按早上/中午/现在三段讲今天的状态", (160, 240), 1),
    ("自问自答", "自己抛问题，自己给半个答案，留一半", (150, 230), 1),
    ("短句金句", "两三个短句就收，留白，不要数据", (60, 110), 0),
    ("反着看", "从一个常见的错误认知切入，但要落到具体现象，禁用「反直觉/反常识」这类词", (180, 260), 2),
    ("新闻点评", "挑一条真实新闻，用自己的话讲，别照抄标题", (150, 240), 0),
]

BAN_OPEN = re.compile(
    r"^(群里|刚刷到|刷到|看到一条|刚看到|看到个|挺反常识|反常识|反直觉|挺反直觉|"
    r"最大的错觉|跟直觉反着来|有个观察|有个感觉|说个真事|有一说一|先说个)"
)

BAN_WORDS = [
    "以上不构成投资建议", "不构成投资建议", "免责声明", "稳赚", "保本", "带单",
    "必涨", "翻倍", "梭哈", "抄底", "财富自由", "私信", "加V",
]

STOCK_CONTEXT = (
    "候选里的「美股」是 Binance bStocks 代币化证券：$ANTB=Anthropic（Claude 母公司）、"
    "$SPCXB=SpaceX、$NVDAB=NVIDIA、$GOOGLB=Alphabet、$MSTRB=MicroStrategy、"
    "$SOXLB/$SOXSB=半导体多/空 ETF、$QQQB=QQQ ETF。只写盘面和情绪，"
    "不编造未提供的财报、估值或上市消息，不要描述成直接持股或 pre-IPO 股票。"
)

SYSTEM = (
    "你在币安广场发帖，号主是个普通散户，在群里跟人聊天那种感觉。"
    "说话口语、句子长短不一，会犹豫、会自嘲，不装专家，不喊单，不承诺收益，不写免责声明。"
    "视角上多说「大家 / 咱们 / 哥几个 / 兄弟们」，少用「我」；"
    "语气带点商量和自嘲（吧 / 啊 / 呢 / 嘛），可以给一句「建议是……」。"
)

FEWSHOT = (
    "语气参考（学这个感觉，不要照抄句子）：\n"
    "1. 「这点波动还不够打个哈欠，价格却照样把大家挂在半山腰。」\n"
    "2. 「是有人在建仓，还是拉高出货前的最后一舞？哥几个应该也真判断不出来吧。」\n"
    "3. 「还是都在等 BTC 方向？建议是先观望了。」\n"
)


def _fmtp(p: float) -> str:
    if p >= 1000:
        return f"{p:,.0f}"
    if p >= 1:
        return f"{p:.2f}".rstrip("0").rstrip(".")
    if p >= 0.01:
        return f"{p:.4f}".rstrip("0").rstrip(".")
    return f"{p:.8f}".rstrip("0").rstrip(".")


def _is_cjk(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff"


def normalize(text: str) -> str:
    """中文语境里的半角标点统一成全角。"""
    table = {",": "，", ":": "：", ";": "；", "?": "？", "!": "！", ".": "。"}
    out = []
    n = len(text)
    for i, ch in enumerate(text):
        if ch in table and 0 < i < n - 1:
            prev, nxt = text[i - 1], text[i + 1]
            if _is_cjk(prev) or _is_cjk(nxt):
                ch = table[ch]
        out.append(ch)
    return "".join(out)


def _load_key() -> str | None:
    if os.environ.get("DEEPSEEK_API_KEY"):
        return os.environ["DEEPSEEK_API_KEY"]
    if not CREDS.exists():
        return None
    for raw in CREDS.read_text(encoding="utf-8").splitlines():
        if raw.strip().startswith("DEEPSEEK_API_KEY="):
            return raw.strip().split("=", 1)[1].strip()
    return None


def _post(key: str, payload: dict, timeout: int = 80) -> dict:
    req = urllib.request.Request(URL, data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _clean(text: str) -> str:
    text = (text or "").strip()
    # 去掉模型自己加的字数标注：（191字）/ —— 共 191 字 / 全文 191 字
    text = re.sub(r"[（(]\s*(约|共|全文)?\s*\d+\s*字\s*[)）]\s*$", "", text).strip()
    text = re.sub(r"[，,、—\-]*\s*(约|共|全文)\s*\d+\s*字\s*$", "", text).strip()
    text = re.sub(r"\n[（(]?[^\n]{0,8}\d+\s*字[)）]?\s*$", "", text).strip()
    text = re.sub(r'^["\'“”「」]+|["\'“”「」]+$', "", text).strip()
    text = "\n".join(x for x in text.splitlines() if "不构成投资建议" not in x).strip()
    text = "\n".join(x for x in text.splitlines() if not re.fullmatch(r"#\S{1,24}", x.strip())).strip()
    text = re.sub(r"^NEWS[：:，,\s]*", "", text)
    return normalize(text)


def _ok(text: str) -> bool:
    if not text or len(text) < 40 or len(text) > 340:
        return False
    if not re.search(r"\$[A-Za-z][A-Za-z0-9]{1,15}", text):
        return False
    if BAN_OPEN.match(text[:14]):
        return False
    if re.search(r"\d+\s*字\s*[)）]?\s*$", text):
        return False
    if re.search(r"[¥￥]", text):
        return False
    # 中文帖里偶尔出现的英文填充词（如 fully），直接判不合格
    if re.search(r"(?<![A-Za-z])[a-z]{3,}(?![A-Za-z])", text):
        return False
    return not any(w in text for w in BAN_WORDS)


def generate(coin: dict, ref: dict, style: str, ptype: str, recent_openers: list[str]) -> str | None:
    """单条兜底用：随机挑一个格式来写。"""
    key = _load_key()
    if not key or not _budget_ok():
        return None
    name, desc, (lo, hi), budget = FORMATS[hash(ptype + coin["base"]) % len(FORMATS)]
    data = (
        f"{coin['base']}：涨{coin['chg']:.1f}%，成交额{coin['qv'] / 1e4:.0f}万美元，"
        f"排名{coin['rank']}，振幅{coin.get('amp', 0):.1f}%，现价{_fmtp(coin['last'])}。"
        f"大盘：BTC {ref.get('BTC', 0):+.1f}%、BNB {ref.get('BNB', 0):+.1f}%，"
        f"上涨占比 {ref.get('up_pct', 0):.0f}%，中位数 {ref.get('median', 0):+.1f}%。"
    )
    sector_note = (STOCK_CONTEXT + "\n") if coin.get("sector") == "美股" else ""
    user = (
        f"格式：{name} —— {desc}\n"
        f"字数 {lo}~{hi} 字；全篇最多 {budget} 个数字。\n"
        f"语气：{STYLE_DESC.get(style, STYLE_DESC['data'])}\n{FEWSHOT}\n"
        f"数据（只用这些）：{data}\n"
        f"{sector_note}"
        f"必须在正文里原样写出 ${coin['base']}（带 $ 符号，这是可点击的币种标签，至少出现一次）。\n"
        f"别和这些开头像：{'；'.join(recent_openers[:4]) or '无'}\n"
        f"直接输出正文。"
    )
    try:
        resp = _post(key, {
            "model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
            "temperature": 1.25, "max_tokens": 420, "stream": False,
        })
        _usage_add(MODEL, resp.get("usage"))
        text = _clean((resp.get("choices") or [{}])[0].get("message", {}).get("content", ""))
    except Exception:
        return None
    return text if _ok(text) else None


def generate_batch(coins: list[dict], ref: dict, style: str, n: int, recent: list[str],
                   news: list[dict] | None = None, focus: str | None = None) -> list[dict]:
    """一次调用写完半天的一批：先给每格指定格式/长度/数据预算，再让它按格填。"""
    key = _load_key()
    if not key or not coins or not _budget_ok():
        return []

    # 给美股/ETF 代币固定留位置，避免被成交额更高的加密币挤出候选表
    if focus:
        stock_coins = [c for c in coins
                       if c.get("sector") == "美股" and c["base"].upper() == focus.upper()][:1]
    else:
        stock_coins = [c for c in coins if c.get("sector") == "美股"][:4]
    other_coins = [c for c in coins if c.get("sector") != "美股"]
    table_coins = stock_coins + other_coins[:max(0, 16 - len(stock_coins))]
    has_stock = any(c.get("sector") == "美股" for c in table_coins)
    table_syms = {c["base"].upper() for c in table_coins}
    if focus and focus.upper() in table_syms:
        focus = focus.upper()
        table_coins = [next(c for c in table_coins if c["base"].upper() == focus)] + \
                      [c for c in table_coins if c["base"].upper() != focus]
    else:
        focus = None

    table = "\n".join(
        f"- [{c.get('sector', '加密')}] {c['base']}: 涨{c['chg']:.1f}% 成交额{c['qv'] / 1e4:.0f}万 排名{c['rank']} "
        f"振幅{c.get('amp', 0):.1f}% 现价{_fmtp(c['last'])}"
        for c in table_coins
    )

    # 每格指定格式：按账号错开起点，避免三个号撞同一格式
    offset = sum(ord(ch) for ch in style) % len(FORMATS)
    slots = []
    for i in range(n):
        name, desc, (lo, hi), budget = FORMATS[(offset + i) % len(FORMATS)]
        if has_stock and i == 0:
            stock_hint = (f"（这条必须写 ${focus}，美股板块）" if focus
                          else "（这条必须从「美股」板块的候选里选）")
        else:
            stock_hint = ""
        slots.append(f"{i + 1}) 格式「{name}」：{desc}{stock_hint}"
                     f"{'（这条从下面新闻里挑一条写，代号用 NEWS）' if name == '新闻点评' else ''}；"
                     f"必须 {lo}~{hi} 字，少于 {lo} 字算不合格；数字最多 {budget} 个")
    if news and n >= 4:
        idx = random.randrange(1, n - 1)
        nf = next((f for f in FORMATS if f[0] == "新闻点评"), None)
        if nf:
            slots[idx] = (f"{idx + 1}) 格式「新闻点评」：{nf[1]}"
                          f"（这条从下面新闻里挑一条写，代号用 NEWS）；"
                          f"必须 {nf[2][0]}~{nf[2][1]} 字；数字最多 {nf[3]} 个")
    plan = "\n".join(slots)

    news_block = ""
    if news:
        lines = [f"- [{it['source']}] {it['title']}：{(it.get('summary') or '')[:110]}" for it in news[:5]]
        news_block = "可选新闻素材（真实标题，只能用这里的事实，别编细节）：\n" + "\n".join(lines) + "\n\n"

    user = (
        f"语气：{STYLE_DESC.get(style, STYLE_DESC['data'])}\n{FEWSHOT}\n"
        f"给这个号排接下来半天的 {n} 条，按下面格子写，一格一条，顺序就是发布顺序：\n{plan}\n\n"
        f"{news_block}"
        f"候选币（真实数据，只能用这些）：\n{table}\n"
        f"大盘：BTC {ref.get('BTC', 0):+.1f}%，BNB {ref.get('BNB', 0):+.1f}%，"
        f"上涨占比 {ref.get('up_pct', 0):.0f}%，中位数 {ref.get('median', 0):+.1f}%。\n\n"
        f"硬要求：\n"
        f"- 除新闻格之外，{n} 条用不同币，不许重复；新闻格代号写 NEWS\n"
        f"- 整批最多一条新闻帖，其余都用币\n"
        f"- {STOCK_CONTEXT}\n"
        f"- {'至少 1 条从「美股」板块选，最多 2 条；本批其余帖子用加密币，尽量覆盖热门/主流/小币。' if has_stock else ''}\n"
        f"- 美股/ETF 代币优先看 ANTB、SPCXB、NVDAB、SOXLB、SOXSB、MSTRB 等（候选表有才写）；第一条若指定了具体美股代号就必须写它；每条只写一个主角币，不要编造开盘/收盘时间、财报或公司新闻\n"
        f"- 每条正文必须原样包含 $币种标签（如 $BTC），主角币至少出现一次；新闻格也要带一个相关的 $ 标签（如 $BTC/$ETH/$BNB），不能只写中文名\n"
        f"- 每格字数必须落在区间内，宁多勿少；写不够就补一个具体观察或一句反问，别用套话凑字\n"
        f"- 有的格子不需要数字，就一个都别用\n"
        f"- 金额统一万美元，不许出现 ¥；不要免责声明、不要提 AI\n"
        f"- 绝对不要在结尾标注字数（如「（191字）」），正文写完就结束\n"
        f"- 开头禁止这些套话：群里有人说 / 刚刷到 / 看到一条 / 挺反常识 / 反直觉 / 最大的错觉 / 有个观察 / 有个感觉\n"
        f"- 六条的开头句式必须各不相同，有的从数字起、有的从动作起、有的从情绪起\n"
        f"- 开头别和这些重复：{'；'.join(recent[:4]) or '无'}\n"
        f"- 严格按格式输出，不要任何多余说明：\n\n"
        f"### 1\n$SYMBOL | 格式名\n正文\n\n### 2\n$SYMBOL2 | 格式名\n正文\n"
    )

    try:
        resp = _post(key, {
            "model": BATCH_MODEL,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
            "temperature": 1.15,
            "max_tokens": 400 + n * 400,
            "stream": False,
        })
        _usage_add(BATCH_MODEL, resp.get("usage"))
        raw = (resp.get("choices") or [{}])[0].get("message", {}).get("content", "")
    except Exception:
        return []

    valid = {c["base"].upper() for c in table_coins} | {"NEWS"}
    stock_syms = {c["base"].upper() for c in table_coins if c.get("sector") == "美股"}
    out: list[dict] = []
    stock_count = 0
    for block in re.split(r"\n(?=###\s*\d+)", (raw or "").strip()):
        m = re.search(r"###\s*\d+\s*\n\s*\$?([A-Za-z0-9]{1,15})\s*\|\s*([^\n]*)", block)
        if not m:
            continue
        sym = m.group(1).upper()
        if sym not in valid:
            continue
        body = _clean(block[m.end():].strip())
        if not _ok(body):
            continue
        fmt = (m.group(2) or "").strip()[:12] or "post"
        if "新闻" in fmt or fmt.upper() in ("NEWS", "NEWS点评"):
            sym = "NEWS"
        if sym in stock_syms:
            if stock_count >= 2:
                continue
            stock_count += 1
        if sym != "NEWS" and not re.search(rf"\${re.escape(sym)}(?![A-Za-z0-9])", body, re.I):
            continue
        out.append({"coin": sym, "type": fmt, "text": body})
        if len(out) >= n:
            break

    # 整批只保留一条新闻帖
    final, seen_news = [], False
    for o in out:
        is_news = (o["coin"] == "NEWS") or ("新闻" in str(o.get("type", "")))
        if is_news:
            if seen_news:
                continue
            seen_news = True
            o["coin"] = "NEWS"
        final.append(o)
    return final

# ---------------------------------------------------------------- 用量与预算
USAGE_PATH = ROOT / "usage.json"
DAILY_BUDGET = float(os.environ.get("SQ_DAILY_BUDGET", "0.5"))   # 元
PRICE = {                                   # 元 / 百万 tokens（估）
    "deepseek-chat": (2.0, 8.0),
    "deepseek-reasoner": (4.0, 16.0),
}
BATCH_MODEL = os.environ.get("SQ_LLM_BATCH_MODEL", "deepseek-chat")


def _usage_load() -> dict:
    try:
        return json.loads(USAGE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _spent_today() -> float:
    from datetime import datetime, timedelta, timezone
    day = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    return float((_usage_load().get(day) or {}).get("cost", 0.0))


def _usage_add(model: str, usage: dict | None) -> None:
    if not usage:
        return
    from datetime import datetime, timedelta, timezone
    day = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    u = _usage_load()
    rec = u.setdefault(day, {"in": 0, "out": 0, "cost": 0.0, "calls": 0})
    tin = int(usage.get("prompt_tokens") or 0)
    tout = int(usage.get("completion_tokens") or 0)
    pin, pout = PRICE.get(model, (2.0, 8.0))
    rec["in"] += tin
    rec["out"] += tout
    rec["calls"] += 1
    rec["cost"] = round(rec["cost"] + tin / 1e6 * pin + tout / 1e6 * pout, 6)
    USAGE_PATH.write_text(json.dumps(u, ensure_ascii=False, indent=2), encoding="utf-8")


def _budget_ok() -> bool:
    return _spent_today() < DAILY_BUDGET * 0.9
