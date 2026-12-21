#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Binance Square 自动发帖（LLM · 分类型 · 草稿队列）

节奏：每号每天 12 条，间隔约 100~140 分钟（随机）。
内容：五种类型轮换（分析/数据/观点/段子/提问），DeepSeek 现写。
     每次预生成 4 条草稿存着，发一条补一条 —— 相当于"后面半天的备货"。
去重：同一个币，同号 72 小时内不重复；跨号 24 小时内不重复；类型不连续重复。

用法：
  poster.py dry        看接下来三条会发什么（会调用 LLM 生成草稿）
  poster.py tick       发一条（systemd timer 调用）
  poster.py post acct1 指定账号立刻发一条
  poster.py refill     只补草稿，不发
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKILL = Path(os.environ.get("SQUARE_SKILL_DIR", str(Path.home() / "agent-skills" / "square-post")))
NODE = os.environ.get("SQUARE_NODE_BIN") or shutil.which("node") or "/usr/bin/node"
STATE_PATH = ROOT / "state.json"
LOG_PATH = ROOT / "post.log"

CAP_PER_DAY = int(os.environ.get("SQ_CAP", "12"))
MIN_GAP_SEC = int(os.environ.get("SQ_GAP", "7200"))
COIN_SELF_H = int(os.environ.get("SQ_COIN_SELF_H", "72"))
COIN_CROSS_H = int(os.environ.get("SQ_COIN_CROSS_H", "24"))
QUEUE_TARGET = int(os.environ.get("SQ_QUEUE", "6"))
MIN_QUOTE_VOL = float(os.environ.get("SQ_MIN_QV", "20000000"))
TOP_N = int(os.environ.get("SQ_TOP_N", "10"))
TZ = timezone(timedelta(hours=8))
QUIET_START = int(os.environ.get("SQ_QUIET_START", "1"))   # 凌晨 1 点
QUIET_END = int(os.environ.get("SQ_QUIET_END", "7"))       # 到早上 7 点

MAJORS = {"BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "LINK", "AVAX", "SUI",
          "TON", "TRX", "DOT", "LTC", "BCH", "NEAR", "APT", "ARB", "OP", "PEPE"}
MAJOR_RATIO = float(os.environ.get("SQ_MAJOR_RATIO", "0.7"))

# Binance 的美股 / ETF 代币（symbol 以 B 结尾，但不要和 BNB / ARB 等加密币混淆）
STOCKS = {
    "ANTB", "SPCXB", "NVDAB", "SOXLB", "SOXSB", "MSTRB", "GOOGLB", "QQQB",
    "TQQQB", "SQQQB", "SNDKB", "MUB", "CRCLB", "NBISB", "EWYB", "SNXXB",
    "KORUB", "TSLAB", "INTCB", "ORCLB", "CRWVB", "SKHYB", "MINIMAXB",
    "COINB", "MUUB", "BABAB", "AAPLB",
}
STOCK_RATIO = float(os.environ.get("SQ_STOCK_RATIO", "0.25"))
STOCK_MIN_QV = float(os.environ.get("SQ_STOCK_MIN_QV", "1000000"))
STOCK_PRIORITY = [
    "ANTB", "SPCXB", "NVDAB", "SOXLB", "SOXSB", "MSTRB", "GOOGLB", "QQQB",
    "SNDKB", "MUB", "CRCLB", "NBISB", "TSLAB", "EWYB", "SNXXB", "KORUB",
    "INTCB", "ORCLB", "CRWVB", "SKHYB", "TQQQB", "SQQQB", "COINB", "MUUB",
    "BABAB", "AAPLB",
]


def _acc_map(env_name: str) -> dict[str, int]:
    """解析形如 SQ_ACC_GAP="acct1=10800,acct2=5400" 的按账号配置。"""
    raw = os.environ.get(env_name, "")
    out: dict[str, int] = {}
    for part in raw.replace(" ", "").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            try:
                out[k.strip()] = int(v)
            except ValueError:
                pass
    return out


ACC_GAP = _acc_map("SQ_ACC_GAP")
ACC_CAP = _acc_map("SQ_ACC_CAP")
ACC_QUEUE = _acc_map("SQ_ACC_QUEUE")


def weighted_pick(pool: list[dict]) -> dict:
    """热门 + 主流优先：流量集中在有热度的标的，冷门币只留小比例。"""
    stocks = [c for c in pool if c.get("sector") == "美股"]
    if stocks and random.random() < STOCK_RATIO:
        return random.choice(stocks)
    hot = [c for c in pool if c.get("hot")]
    majors = [c for c in pool if c["base"].upper() in MAJORS]
    if hot and random.random() < 0.5:
        return random.choice(hot)
    if majors and random.random() < MAJOR_RATIO:
        return random.choice(majors)
    return random.choice(pool)

TYPE_PLAN = {
    "data": ["analysis", "data", "opinion", "analysis", "meme", "question"],
    "casual": ["meme", "question", "opinion", "casual_analysis", "meme", "analysis"],
    "review": ["analysis", "opinion", "data", "analysis", "question", "meme"],
}
TYPE_PLAN["casual"] = ["meme", "question", "opinion", "analysis", "meme", "data"]


def log(msg: str) -> None:
    line = f"[{datetime.now(TZ):%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _h(s: str) -> str:
    return hashlib.md5(s.encode("utf-8")).hexdigest()[:12]


def load_keys() -> dict[str, str]:
    out: dict[str, str] = {}
    p = ROOT / "keys.env"
    if not p.exists():
        return out
    for raw in p.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if not raw or raw.startswith("#") or "=" not in raw:
            continue
        k, v = raw.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"counts": {}, "last": {}, "recent": {}, "used": {}, "drafts": {}, "lastType": {}}


def save_state(s: dict) -> None:
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_PATH)


def get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def fmt_usd(x: float) -> str:
    if x >= 1e8:
        return f"{x / 1e8:.1f} 亿"
    if x >= 1e4:
        return f"{x / 1e4:.0f} 万"
    return f"{x:.0f}"


def fmt_price(p: float) -> str:
    if p >= 1000:
        return f"{p:,.0f}"
    if p >= 1:
        return f"{p:.2f}".rstrip("0").rstrip(".")
    if p >= 0.01:
        return f"{p:.4f}".rstrip("0").rstrip(".")
    return f"{p:.6f}".rstrip("0").rstrip(".")


# ---------------------------------------------------------------- 行情
EXCLUDE_BASE = {"USDC", "FDUSD", "TUSD", "BUSD", "DAI", "USDP", "EUR", "AEUR", "PAXG", "WBTC"}


BAD_SUFFIX = ("UP", "DOWN", "BULL", "BEAR")


def is_stable(base: str, price: float = 0.0, amp: float = 99.0) -> bool:
    """稳定币/锚定币不出现在帖子里：没有叙事价值。"""
    b = base.upper()
    if b.startswith("USD") or b.endswith("USD") or b.startswith("EUR"):
        return True
    if b in {"AEUR", "PAXG", "XAUT", "DAI", "TUSD", "BUSD", "FDUSD", "USDP"}:
        return True
    if amp < 0.8 and 0.9 <= price <= 1.1:
        return True
    return False


def _scan(data: list[dict], min_qv: float, lo: float, hi: float) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    ref: dict[str, float] = {}
    all_chgs: list[float] = []
    for d in data:
        sym = str(d.get("symbol") or "")
        if not sym.endswith("USDT"):
            continue
        base = sym[:-4]
        if base in EXCLUDE_BASE or any(b in base for b in BAD_SUFFIX):
            continue
        is_stock = base.upper() in STOCKS
        try:
            chg = float(d["priceChangePercent"])
            qv = float(d["quoteVolume"])
            last = float(d["lastPrice"])
            cnt = int(d.get("count") or 0)
            high = float(d["highPrice"])
            low = float(d["lowPrice"])
        except Exception:
            continue
        if qv > 3_000_000 and not is_stock:
            all_chgs.append(chg)
        if base in ("BTC", "BNB"):
            ref[base] = chg
        if qv < min_qv and not (is_stock and qv >= STOCK_MIN_QV):
            continue
        # 主流币 / 美股代币不受涨跌幅区间限制（BTC 经常只动 1%，美股波动通常更小）
        if base.upper() not in MAJORS and not is_stock and not (lo <= chg <= hi):
            continue
        amp = ((high - low) / low * 100.0) if low > 0 else 0.0
        if is_stable(base, last, amp):
            continue
        rows.append({"base": base, "sym": sym, "chg": chg, "qv": qv, "last": last,
                     "cnt": cnt, "amp": amp, "sector": "美股" if is_stock else "加密"})
    rows.sort(key=lambda r: -r["qv"])
    for i, r in enumerate(rows, 1):
        r["rank"] = i
        # 热门：成交额前 10，或者涨幅 >= 8% 且成交额也不算低（>= 1000 万）
        r["hot"] = (i <= 10) or (r["chg"] >= 8.0 and r["qv"] >= 10_000_000)
    ref["up_pct"] = (sum(1 for c in all_chgs if c > 0) / len(all_chgs) * 100.0) if all_chgs else 0.0
    ref["median"] = statistics.median(all_chgs) if all_chgs else 0.0
    return rows, ref


def fetch_market() -> tuple[list[dict], dict]:
    data = get_json("https://api.binance.com/api/v3/ticker/24hr")
    best: tuple[list[dict], dict] = ([], {})
    # 行情差的时候自动放宽门槛，保证总有东西可写
    for min_qv, lo, hi in ((MIN_QUOTE_VOL, 1.5, 30.0),
                           (MIN_QUOTE_VOL / 2, 0.8, 45.0),
                           (5_000_000, 0.3, 80.0),
                           (1_000_000, -20.0, 200.0),
                           (300_000, -100.0, 1000.0)):
        rows, ref = _scan(data, min_qv, lo, hi)
        if len(rows) > len(best[0]):
            best = (rows, ref)
        # 只统计加密币，避免美股代币把阈值抬满后错过更多加密候选
        if sum(1 for r in rows if r.get("sector") != "美股") >= 20:
            break
    return best


# ---------------------------------------------------------------- 去重
def coin_blocked(state: dict, acc: str, base: str) -> bool:
    now = time.time()
    sym = base + "USDT"
    for it in state.get("recent", {}).get(acc, []):
        if it.get("sym") == sym and now - it.get("ts", 0) < COIN_SELF_H * 3600:
            return True
    for other, items in state.get("recent", {}).items():
        if other == acc:
            continue
        for it in items:
            if it.get("sym") == sym and now - it.get("ts", 0) < COIN_CROSS_H * 3600:
                return True
    return False


def next_type(state: dict, acc: str, style: str) -> str:
    """按顺序轮换类型，不会连着两次同一个。"""
    plan = TYPE_PLAN.get(style, TYPE_PLAN["data"])
    idx = int(state.setdefault("typeIdx", {}).get(acc, 0))
    t = plan[idx % len(plan)]
    state["typeIdx"][acc] = idx + 1
    return t


def recent_openers(n: int = 6) -> list[str]:
    p = ROOT / "posts.jsonl"
    if not p.exists():
        return []
    ops: list[str] = []
    try:
        for line in p.read_text(encoding="utf-8").splitlines()[-n:]:
            try:
                t = json.loads(line).get("text") or ""
                first = t.split("\n")[0][:24].strip()
                if first:
                    ops.append(first)
            except Exception:
                continue
    except Exception:
        pass
    return ops


# ---------------------------------------------------------------- 草稿队列
def refill(state: dict, keys: dict[str, str], coins: list[dict], ref: dict) -> int:
    import llm
    import news as news_mod
    try:
        fresh_news = news_mod.fetch(6)
    except Exception:
        fresh_news = []
    made = 0
    stock_rotation = int(state.get("stockRot", 0))
    for ai, acc in enumerate(keys):
        q = state.setdefault("drafts", {}).setdefault(acc, [])
        style = style_of(acc, keys)
        if acc not in state.get("typeIdx", {}):
            state.setdefault("typeIdx", {})[acc] = list(keys).index(acc) * 2
        guard = 0
        # 优先一次性批量生成（省 token）：一次调用写完这个号的半天量
        need = ACC_QUEUE.get(acc, QUEUE_TARGET) - len(q)
        if need > 0 and os.environ.get("SQ_BATCH", "1") == "1":
            taken = {d.get("coin") for d in q}
            for other_acc, other_q in state.get("drafts", {}).items():
                if other_acc != acc:
                    taken |= {d.get("coin") for d in other_q}
            # 候选池里给美股代币固定留位置，避免被高成交额的加密币挤出前 60
            stock_cands = [c for c in coins
                           if c.get("sector") == "美股" and c["base"] not in taken][:12]
            other_cands = [c for c in coins
                           if c.get("sector") != "美股" and c["base"] not in taken]
            cands = stock_cands + other_cands[:max(0, 60 - len(stock_cands))]
            if not cands:
                cands = coins[:60]   # 池子太小就允许跨号复用，不能空手
            if cands:
                acc_news = [fresh_news[ai % len(fresh_news)]] if fresh_news else []
                stock_avail = sorted(
                    (c["base"] for c in cands
                     if c.get("sector") == "美股" and c["base"] in STOCK_PRIORITY),
                    key=STOCK_PRIORITY.index,
                )
                focus = (stock_avail[(ai + stock_rotation) % len(stock_avail)]
                         if stock_avail else None)
                got = llm.generate_batch(cands, ref, style, need, recent_openers(), acc_news, focus)
                for item in got:
                    q.append({"coin": item["coin"], "type": item["type"], "text": item["text"],
                              "ts": datetime.now(TZ).isoformat(timespec="seconds")})
                    made += 1
                if got:
                    save_state(state)

        while len(q) < QUEUE_TARGET and guard < 12:
            guard += 1
            taken = {d.get("coin") for d in q}
            # 其他账号草稿里已经占用的币，也要排除（跨账号不同币）
            for other_acc, other_q in state.get("drafts", {}).items():
                if other_acc != acc:
                    taken |= {d.get("coin") for d in other_q}
            # 逐级放宽：先按全部规则，再只按本号冷却，最后不限
            cands = coins[:max(TOP_N, 30)]
            pool = [c for c in cands if c["base"] not in taken and not coin_blocked(state, acc, c["base"])]
            if not pool:
                pool = [c for c in cands if c["base"] not in taken
                        and not any(it.get("sym") == c["sym"] and time.time() - it.get("ts", 0) < COIN_SELF_H * 3600
                                    for it in state.get("recent", {}).get(acc, []))]
            if not pool:
                pool = [c for c in cands if c["base"] not in taken]
            if not pool:
                break
            if not pool:
                break
            coin = weighted_pick(pool)
            ptype = next_type(state, acc, style)
            text = None
            for _ in range(3):
                text = llm.generate(coin, ref, style, ptype, recent_openers())
                if text:
                    break
            if not text:
                break
            q.append({"coin": coin["base"], "type": ptype, "text": text,
                      "ts": datetime.now(TZ).isoformat(timespec="seconds")})
            state.setdefault("lastType", {})[acc] = ptype
            made += 1
    state["stockRot"] = stock_rotation + 1
    if made:
        save_state(state)
    return made


def style_of(acc: str, keys: dict[str, str]) -> str:
    order = list(keys)
    idx = order.index(acc) if acc in order else 0
    return ["data", "casual", "review"][idx % 3]


# ---------------------------------------------------------------- 模板兜底
def template_text(coin: dict, ref: dict) -> str:
    bits = [
        f"${coin['base']} 今天 {coin['chg']:+.1f}%，成交额 {fmt_usd(coin['qv'])}美元，排第 {coin['rank']}。",
        f"日内振幅 {coin.get('amp', 0):.1f}%，量能${'跟得上' if coin['qv'] > 1e7 else '一般'}。",
        random.choice(["我只看量能不能续上。", "先记着，明天再看。", "这种我一般只看着不动。"]),
    ]
    return "\n".join(bits)


# ---------------------------------------------------------------- 发布
def publish(key: str, text: str) -> tuple[bool, str]:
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


def record(acc: str, coin: str, text: str, raw: str, ptype: str) -> None:
    import re
    m = re.search(r"ID:\s*(\d+)", raw)
    link = re.search(r"Link:\s*(\S+)", raw)
    entry = {
        "ts": datetime.now(TZ).isoformat(timespec="seconds"),
        "acc": acc,
        "coin": coin,
        "type": ptype,
        "text": text,
        "postId": m.group(1) if m else None,
        "link": link.group(1) if link else None,
    }
    with (ROOT / "posts.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def mark(state: dict, acc: str, base: str) -> None:
    today = f"{datetime.now(TZ):%Y-%m-%d}"
    counts = state.setdefault("counts", {}).setdefault(today, {})
    counts[acc] = counts.get(acc, 0) + 1
    state.setdefault("last", {})[acc] = time.time()
    recent = state.setdefault("recent", {}).setdefault(acc, [])
    recent.append({"sym": base + "USDT", "ts": time.time()})
    state["recent"][acc] = recent[-200:]


def prune_used(state: dict, days: int = 7) -> None:
    cutoff = time.time() - days * 86400
    used = state.get("used") or {}
    state["used"] = {k: v for k, v in used.items() if v > cutoff}


def send_one(state: dict, acc: str, keys: dict[str, str], coins: list[dict], ref: dict) -> bool:
    q = state.setdefault("drafts", {}).setdefault(acc, [])
    if not q:
        refill(state, {acc: keys[acc]}, coins, ref)
    if not q:
        coin = random.choice(coins[:TOP_N])
        text, ptype, base = template_text(coin, ref), "模板", coin["base"]
    else:
        d = q.pop(0)
        text, ptype, base = d["text"], d.get("type", "?"), d["coin"]
    ok, out = publish(keys[acc], text)
    if ok:
        try:
            mark(state, acc, base)
            record(acc, base, text, out, ptype)
            save_state(state)
        except Exception as e:  # noqa: BLE001
            log(f"记账失败（已发出）：{e!r}")
        log(f"{acc} [{ptype}] 发出 {base}（{len(text)} 字，队列剩 {len(q)}）")
    else:
        log(f"{acc} 发布失败 → {out}")
        if q is not None:
            q.insert(0, {"coin": base, "type": ptype, "text": text, "ts": datetime.now(TZ).isoformat(timespec="seconds")})
    return ok


# ---------------------------------------------------------------- 命令
def cmd_dry() -> None:
    keys = load_keys()
    state = load_state()
    coins, ref = fetch_market()
    log(f"候选 {len(coins)}｜上涨 {ref.get('up_pct',0):.0f}% 中位数 {ref.get('median',0):+.1f}%")
    made = refill(state, keys, coins, ref)
    log(f"本轮补了 {made} 条草稿")
    for acc in keys:
        q = state.get("drafts", {}).get(acc, [])
        if not q:
            print(f"\n===== {acc}：没有草稿")
            continue
        d = q[0]
        print(f"\n===== {acc} [{d['type']}] → {d['coin']}（队列 {len(q)} 条）=====\n{d['text']}")


def cmd_refill() -> None:
    keys = load_keys()
    state = load_state()
    coins, ref = fetch_market()
    made = refill(state, keys, coins, ref)
    log(f"补草稿 {made} 条：" + ", ".join(f"{k}={len(v)}" for k, v in state.get("drafts", {}).items()))


def cmd_post(acc: str) -> None:
    keys = load_keys()
    if acc not in keys:
        log(f"没有账号 {acc}，可选：{list(keys)}")
        return
    state = load_state()
    coins, ref = fetch_market()
    send_one(state, acc, keys, coins, ref)


def in_quiet_hours() -> bool:
    h = datetime.now(TZ).hour
    if QUIET_START <= QUIET_END:
        return QUIET_START <= h < QUIET_END
    return h >= QUIET_START or h < QUIET_END


def cmd_tick() -> None:
    if in_quiet_hours():
        log(f"静默时段 {QUIET_START:02d}:00-{QUIET_END:02d}:00，不发布")
        return
    keys = load_keys()
    if not keys:
        log("keys.env 为空")
        return
    state = load_state()
    today = f"{datetime.now(TZ):%Y-%m-%d}"
    counts = state.setdefault("counts", {}).setdefault(today, {})
    coins, ref = fetch_market()
    if not coins:
        log("没有候选")
        return

    need_refill = any(len(state.get("drafts", {}).get(a, [])) < 2 for a in keys)
    if need_refill:
        made = refill(state, keys, coins, ref)
        if made:
            log(f"补齐草稿 {made} 条")

    for acc in keys:
        cap = ACC_CAP.get(acc, CAP_PER_DAY)
        done = counts.get(acc, 0)
        if done >= cap:
            log(f"{acc} 今日 {done}/{cap} 已满")
            continue
        last = float(state.get("last", {}).get(acc, 0))
        base_gap = ACC_GAP.get(acc, MIN_GAP_SEC)
        gap = base_gap * random.uniform(0.83, 1.17)
        if time.time() - last < gap:
            log(f"{acc} 距上条 {int((time.time()-last)/60)} 分钟，目标 {int(gap/60)} 分钟，跳过")
            continue
        if send_one(state, acc, keys, coins, ref):
            time.sleep(4)


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "tick"
    if arg == "dry":
        cmd_dry()
    elif arg == "tick":
        cmd_tick()
    elif arg == "refill":
        cmd_refill()
    elif arg == "post":
        cmd_post(sys.argv[2] if len(sys.argv) > 2 else "acct1")
    else:
        print(__doc__)
