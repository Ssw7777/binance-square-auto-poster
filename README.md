# Binance Square Auto Poster · 币安广场自动发帖

> 自托管 · 多账号 · LLM 文案 · 13 种写法 · 行情/新闻素材 · 草稿队列 · 数据复盘 · 本地看板

**本项目是独立自托管工具，不是 Binance 官方产品，与 Binance 无隶属关系。**

**English:** A self-hosted, multi-account Binance Square posting assistant. It pulls live market data, writes Chinese posts with an LLM in 13 rotating formats, queues drafts, enforces per-account rate limits and quiet hours, collects stats, produces daily reviews, watches Binance Square campaigns, and serves a small local dashboard. Not affiliated with Binance. Use at your own risk.

---

## ⚠️ 风险声明 / Risk Disclaimer

- 本项目仅供学习、研究和自托管工具参考，**不构成投资、财务、法律或税务建议**。
- 自动发帖、AI 生成内容、外部 API 调用**可能违反币安广场平台规则、OpenAPI 使用条款或当地法规**，账号处罚、API 限制等风险由使用者自行承担。
- 本项目按 MIT "AS IS" 提供，不保证可用性、准确性或持续维护。第三方接口（Binance、DeepSeek、RSS 源）随时可能变化。
- **不要**把 API Key、Cookie、私钥、助记词、钱包密码写进代码或提交到仓库。本仓库不包含任何真实凭据、真实账号数据或已发布内容。
- 不要用它刷量、发虚假信息、诱导交易或规避平台风控；请遵守平台条款和所在地区法律。

---

## 功能 / Features

- **多账号**：账号标签由 `keys.env` 的 key 决定（示例 `acct1` / `acct2` / `acct3`），支持按账号单独设置频率与草稿数量。
- **行情驱动**：读取 Binance 24h ticker，过滤稳定币；**热门币**（成交额前 10 或 涨幅 ≥8% 且成交额 ≥1000 万美元）+ **主流币**加权，冷门币只占小比例。
- **板块覆盖**：支持 Binance bStocks **美股/ETF 代币化证券**（`ANTB`=Anthropic、`SPCXB`=SpaceX、`NVDAB`、`SOXLB`、`SOXSB`、`MSTRB`、`GOOGLB`、`QQQB` 等 26 个标的）；每个批次至少 1 条、最多 2 条美股板块，其余覆盖加密热门/主流/小币。可调 `SQ_STOCK_RATIO` / `SQ_STOCK_MIN_QV`。它们是代币化敞口，不等同于直接持股或 pre-IPO。
- **13 种写法**：观点流 / 段子 / 单点数据 / 双数据对比 / 提问互动 / 盘面复盘 / 清单式 / 场景切入 / 时间线 / 自问自答 / 短句金句 / 反着看 / 新闻点评。字数与“允许出现的数字个数”按格式浮动（约 50~300 字）。
- **币种标签**：每条正文强制保留可点击的 `$币种` 标签（主角币至少出现一次）；这是币安广场内容返佣归因的前提，不能只写中文名。
- **草稿队列**：按批发草稿，发布时只从队列取，不反复调用模型；默认每批 3~6 条。
- **防重复**：同币同号 72 小时、跨号 24 小时不重复；同批开头句式查重；同批最多 1 条新闻帖。
- **质量过滤**：禁用套话开头、禁用 ¥/￥ 金额、禁止免责声明/招生/喊单词、去掉模型自加的字数标注、半角标点归一。
- **静默时段**：默认 01:00–07:00 不发帖（按东八区）。
- **新闻素材**：Cointelegraph / Decrypt / The Block RSS + Binance 公告接口；只取标题与摘要，按关键词筛选加密相关新闻。新闻帖由模型改写，不照抄标题。
- **数据统计**：每 30 分钟抓取帖子浏览/点赞/评论等公开数据。
- **每日复盘**：09:30 生成 Markdown 复盘 + 结构化 JSON；**只报告，不删除**（官方 OpenAPI 没有删除接口）。
- **活动监控**：09:40 抓取 Binance 公告接口，筛出 Square / Write to Earn / 创作 / 直播相关活动，增量写入 `campaigns.json`。
- **本地看板**：纯标准库 HTTP 服务；按账号淡色区分、两栏每栏 5 条、时间两行显示、每人一栏统计。
- **可选 X 工具**：`x_to_square.py`（X → 广场，需 X Bearer Token）和 `x_sync.py`（广场 → X，需 OAuth 1.0a 用户凭据），默认不启用。

---

## 目录结构

```text
square-auto-open/
├── poster.py          # 主程序：选币、草稿队列、频率/静默控制、发帖
├── llm.py             # DeepSeek 文案生成（13 格式、过滤、用量预算）
├── news.py            # 新闻抓取与关键词过滤
├── stats.py           # 帖子数据抓取
├── review.py          # 每日复盘（只读，不删除）
├── campaigns.py       # Binance 广场活动/公告监控
├── preview.py         # 每个号生成一篇样例，不发布
├── server.py          # 本地看板
├── x_to_square.py     # 可选：X → 广场
├── x_sync.py          # 可选：广场 → X
├── keys.env.example   # 广场 API Key 示例
├── llm.env.example    # DeepSeek Key 示例
├── x-creds.env.example
├── x-credentials.env.example
├── deploy/            # systemd 模板与 Caddy 示例
├── requirements.txt
├── LICENSE
└── README.md
```

运行后本地数据文件（均已 `.gitignore`）：

```text
keys.env / llm.env / x-*.env     密钥
state.json                       队列、计数、去重状态
posts.jsonl                      已发布内容归档
stats.json / stats.log           浏览等数据
usage.json                       LLM token / 估算费用
review-*.md / review.json / avoid.json
campaigns.json / campaigns.log / news-seen.json
post.log
```

---

## 依赖

- **Python 3.10+**，只用标准库（无需 pip 安装）
- **Node.js 18+**，用于调用官方币安广场发帖脚本（`square-post` 技能自带 `scripts/post-text.mjs`）
- **Binance Square OpenAPI Key**（每个广场账号一个；按官方渠道申请）
- **DeepSeek API Key**
- **systemd**（定时任务）；可选 Caddy/Nginx（看板反代）

> 本项目的发布动作依赖官方 `binance/binance-skills-hub` 里的 `square-post` 技能脚本。按官方仓库说明安装，默认路径 `~/agent-skills/square-post`；也可以用环境变量 `SQUARE_SKILL_DIR` 指定。Node 路径可用 `SQUARE_NODE_BIN` 指定；默认找 `node` 或 `/usr/bin/node`。

---

## 快速开始

```bash
git clone https://github.com/Ssw7777/binance-square-auto-poster.git
cd binance-square-auto-poster

# 1) 准备密钥文件（权限 600）
cp keys.env.example keys.env
cp llm.env.example llm.env
chmod 600 keys.env llm.env

# 2) 编辑 keys.env：把 acct1/acct2/acct3 换成你的广场 API Key
#    编辑 llm.env：填入 DEEPSEEK_API_KEY

# 3) 先只看不发布
python3 preview.py            # 每个号生成一篇样例（会调用 LLM，不发布）
python3 poster.py dry         # 补草稿并打印队列首条（不发布）

# 4) 真发布一条（确认无误后）
python3 poster.py post acct1
```

> 首次运行前请确认官方 `square-post` 技能已安装，并已用 `--text` 在测试中验证过能发帖。

---

## 发布节奏与配置

所有配置都通过环境变量；可在 systemd 服务里设置。

| 变量 | 默认值 | 说明 |
|---|---|---|
| `SQ_CAP` | `12` | 每个账号每天最多发几条 |
| `SQ_GAP` | `7200` | 默认发帖间隔（秒），实际会乘 0.83~1.17 的随机抖动 |
| `SQ_QUEUE` | `6` | 队列目标条数；每批最多生成这么多 |
| `SQ_QUIET_START` | `1` | 静默开始（小时，东八区） |
| `SQ_QUIET_END` | `7` | 静默结束（小时，东八区） |
| `SQ_ACC_GAP` | — | 按账号覆盖间隔：`acct1=10800,acct2=5400` |
| `SQ_ACC_CAP` | — | 按账号覆盖日上限：`acct1=6,acct2=12` |
| `SQ_ACC_QUEUE` | — | 按账号覆盖队列目标：`acct1=3,acct2=6` |
| `SQ_MAJOR_RATIO` | `0.7` | 非热门情况下，主流币被选中的概率 |
| `SQ_STOCK_RATIO` | `0.25` | 单条兜底时挑美股/ETF 代币的概率 |
| `SQ_STOCK_MIN_QV` | `1000000` | 美股/ETF 代币的最低 24h 成交额（普通币用 `SQ_MIN_QV`） |
| `SQ_MIN_QV` | `20000000` | 最低 24h 成交额（美元） |
| `SQ_COIN_SELF_H` | `72` | 同账号同币冷却（小时） |
| `SQ_COIN_CROSS_H` | `24` | 跨账号同币冷却（小时） |
| `SQ_DAILY_BUDGET` | `0.5` | DeepSeek 每日估算预算（元），达到 90% 停止生成 |
| `SQ_LLM_MODEL` | `deepseek-chat` | 单条生成模型 |
| `SQ_LLM_BATCH_MODEL` | `deepseek-chat` | 批量生成模型（可试 `deepseek-reasoner`） |
| `SQUARE_SKILL_DIR` | `~/agent-skills/square-post` | 官方技能目录 |
| `SQUARE_NODE_BIN` | 自动查找 `node` | Node 可执行文件 |
| `SQUARE_AUTO_ROOT` | 脚本所在目录 | 数据目录（看板、stats 用） |
| `SQUARE_DASH_PORT` | `8103` | 看板端口 |

> 注意：`deepseek-reasoner` 的推理 token 会占用 `max_tokens`，批量生成可能返回空内容；默认使用 `deepseek-chat` 更稳定。模型价格和可用性请以 DeepSeek 官方为准。

示例（三号 3 小时一条、每天 6 条，静默 01:00–07:00）：

```ini
Environment=SQ_ACC_GAP=acct1=10800,acct2=10800,acct3=10800
Environment=SQ_ACC_CAP=acct1=6,acct2=6,acct3=6
Environment=SQ_ACC_QUEUE=acct1=3,acct2=3,acct3=3
Environment=SQ_QUIET_START=1
Environment=SQ_QUIET_END=7
```

---

## systemd 部署

先把仓库放到 `~/square-auto`，再按 `deploy/` 里的模板安装。模板中的 `youruser` 和 `%h` 请按实际用户名/家目录替换。

```bash
sudo cp deploy/square-auto.service deploy/square-auto.timer \
        deploy/square-batch.service deploy/square-batch.timer \
        deploy/square-stats.service deploy/square-stats.timer \
        deploy/square-review.service deploy/square-review.timer \
        deploy/square-campaigns.service deploy/square-campaigns.timer \
        /etc/systemd/system/
# 按需把模板里的 User / WorkingDirectory / ExecStart 改成你的用户和路径
sudo systemctl daemon-reload
sudo systemctl enable --now square-auto.timer square-batch.timer \
  square-stats.timer square-review.timer square-campaigns.timer
```

定时任务：

| 服务 | 频率 | 作用 |
|---|---|---|
| `square-auto` | 每 5 分钟检查 | 到间隔就发一条，静默时段跳过 |
| `square-batch` | 每天 08:00 / 20:00 | 批量补草稿 |
| `square-stats` | 每 30 分钟 | 抓浏览/点赞/评论 |
| `square-review` | 每天 09:30 | 生成复盘报告（不删除） |
| `square-campaigns` | 每天 09:40 | 查广场活动公告 |

看板：

```bash
sudo cp deploy/square-dash.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now square-dash
curl http://127.0.0.1:8103/
```

反代示例见 `deploy/Caddyfile.example`；如看板与数据不在同一目录，设置 `SQUARE_AUTO_ROOT`。

---

## 看板说明

- 顶部按账号显示：今日已发 / 今日浏览 / 总浏览 / 平均。
- 每个账号使用不同淡色底与左边色条。
- 两栏布局：**先列完左栏再列右栏**，左栏最后一条的时间早于右栏第一条，按时间连续。
- 每页 10 条（5+5），时间分两行显示（日期小字、时间加粗大字）。
- 新闻帖显示「新闻」标签，不显示 `$币种`。

---

## 关于收益（重要，请先读）

币安广场「内容挖矿 / Write to Earn」的返佣和浏览**不是一回事**：

- 读者通常需要**点击帖子里的币种标签（如 `$BTC`）或交易组件**，并**完成合格交易**（现货/杠杆/合约/闪兑），你才能拿到净交易手续费的返佣。
- 基础返佣约 **20%**；每周按基础佣金排名前 100 的创作者还有加成，最高合计约 **50%**；具体比例、资格、结算和税以 Binance 官方公告为准。
- 结算通常按周、以 **USDC** 发放到资金账户，且有最低发放门槛（例如 0.1 USDC）。活动规则会变，请以最新官方公告/FAQ 为准。
- **浏览量高 ≠ 收益高**。本项目只负责内容生产与节奏控制，**不保证**任何曝光、交易或收益。
- 如果帖子正文里没有 `$币种` 标签，读者通常没有可点击的交易入口，**返佣基本为 0**；之前某些生成版本曾丢失 `$` 标签，公开版已重新强制保留并做校验。
- 本仓库的 `review.py` **不执行任何删除**；平台侧 API 也不提供官方删除接口，避免使用 Cookie 等登录态是出于安全与封号风险考虑。

---

## 安全建议

1. `keys.env`、`llm.env`、`x-*.env` 设为 `chmod 600`，并确保不被提交。
2. **不要**把网页 Cookie、钱包私钥、助记词、交易所登录凭据放进本工具。若需自动化，请使用官方 OpenAPI Key 并限制来源/权限。
3. 为自动化准备独立的 VPS 用户和目录，按需限制出站网络。
4. 定期轮换 Key；泄露后立即在 Binance / DeepSeek 后台撤销。
5. 不要用多账号刷量或重复相同内容规避风控。
6. 日志以及 `posts.jsonl` 可能包含账号标识和内容，分享前请自行脱敏。

---

## 已知限制

- 文本发帖依赖官方 `square-post` 技能的 Node 脚本；当前主流程**未发送图片/视频**，只发文本。
- Binance 广场/公告/内部接口与 RSS 源均可能随时变更或限流。
- 13 种格式由 LLM 生成，质量仍有波动；本项目已做禁语、去重、字数/长度过滤，但不能保证每篇都满意。
- 看板是单机工具，无多用户登录；请只绑定 `127.0.0.1`，通过反代加访问控制。
- 本项目不提供投资建议，也不提供“保证收益”的文案。

---

## License

MIT © 2026 Ssw7777
