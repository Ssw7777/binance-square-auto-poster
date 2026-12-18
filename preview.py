#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""各写一篇给你看（只生成、不发布）
用法： python3 preview.py [类型]
"""
import random
import sys

import llm
import poster

keys = poster.load_keys()
state = poster.load_state()
coins, ref = poster.fetch_market()

print(f"[行情] 候选 {len(coins)} 个 | 上涨占比 {ref.get('up_pct', 0):.0f}% | "
      f"中位数 {ref.get('median', 0):+.1f}% | BTC {ref.get('BTC', 0):+.1f}%\n")

want = sys.argv[1] if len(sys.argv) > 1 else ""
used = set()
used_types = set()
for acc in keys:
    pool = [c for c in coins[:30] if c["base"] not in used and not poster.coin_blocked(state, acc, c["base"])]
    if not pool:
        pool = [c for c in coins[:30] if c["base"] not in used] or coins[:30]
    coin = random.choice(pool)
    used.add(coin["base"])
    style = poster.style_of(acc, keys)
    ptype = want or poster.next_type(state, acc, style)
    for _ in range(3):
        if ptype not in used_types:
            break
        ptype = poster.next_type(state, acc, style)
    used_types.add(ptype)
    text = None
    for _ in range(3):
        text = llm.generate(coin, ref, style, ptype, poster.recent_openers())
        if text:
            break
    print("=" * 52)
    print(f"{acc}  [{ptype}]  ${coin['base']}  {len(text or '')} 字")
    print("=" * 52)
    print(text or "（生成失败）")
    print()
