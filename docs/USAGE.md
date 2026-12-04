# 使用说明（USAGE）

> 适用版本：CryptoQuant Sim v1.0 · Python 3.10+ · 零第三方依赖
> 全链路时间统一为 **UTC 毫秒**；报告展示层同时给出北京时间（UTC+8）。

---

## 1. 运行环境

```bash
python --version                 # 3.10+
python -S -m quantbt.cli --help  # 禁用 site-packages 也应正常（N-01）
```

不需要 `pip install`。所有数据、指标、撮合、报告（含 SVG 图表）均为 Python 标准库实现。

---

## 2. 五个子命令

| 命令 | 作用 | 常用参数 |
|---|---|---|
| `backtest` | 历史回测 | `--config --strategy --params --data-path --bars --seed --walk-forward --cost-stress --grid --run-grid --portfolio --portfolio-rule --fee-bps --slip-bps --initial-cash --position-sizing --rebalance-bps` |
| `paper` | 实盘只读信号模拟 | `--live / --replay --max-bars --config -o` |
| `validate` | 数据质量 + 防前视 + 安全自检 | `--truncate-at --output` |
| `list-strategies` | 列出策略、默认参数、warmup | — |
| `make-sample-data` | 生成**标注为合成**的示例 CSV | `--out --bars --seed --interval --symbols` |

公共参数：`--config/-c`、`--symbols`（逗号分隔）、`--interval`（1m/3m/5m/15m/30m/1h/2h/4h/6h/8h/12h/1d）、`--start`、`--end`（UTC）、`--strategy`、`--params`（JSON）、`--output/-o`、`--data-source`、`--data-path`、`--seed`、`--bars`。

成本与仓位系数（v1.1）：`--fee-bps`、`--maker-bps`、`--slip-bps`、`--initial-cash`、`--max-position-weight`、`--min-notional`、`--rebalance-bps`、`--position-sizing {equal_weight,per_symbol}`、`--fill-price {next_open,close}`、`--allow-short`。`equal_weight` 会把目标权重按标的数均分，避免多标的超配导致大量「现金不足」拒单。

```bash
# 非法参数会清晰报错并返回 2
python -m quantbt.cli backtest --interval 2m
# [ERROR] ConfigError: invalid config: - run.interval must be one of ...
```

`--data-path` 会自动把数据源切到 `csv`；`--strategy` 切换策略时会自动切换为该策略的默认参数。

---

## 3. 数据

### 3.1 三种数据源（F-01）

| `data.source` | 说明 | 真实性 |
|---|---|---|
| `synthetic` | 内置 GBM + 波动聚集生成器，完全由 `seed` 决定 | **合成**，每根 bar `synthetic=true`，报告红字警示 |
| `csv` | 读取用户自有 / 交易所归档 K 线 | 真实（来源由用户提供，报告记录路径与行数） |
| `binance` | 公开只读 `GET /api/v3/klines`，无需 API Key | 真实；网络失败时请降级为 CSV / `replay` |

**CSV 格式**（首行表头，字段可用常见别名，见 `quantbt/data/csv_feed.py`）：

```csv
open_time,open,high,low,close,volume,symbol,is_closed,synthetic
1704067200000,30000.0,30150.0,29900.0,30050.0,123.4,BTC/USDT,1,0
```

- `open_time` 为 **UTC 毫秒**，必须按完整分钟切片对齐（如 15m 必须能被 900000 整除）
- `is_closed=0` 的未走完 K 线会被**丢弃**，绝不用于信号
- 质量校验会拒绝：缺列、乱序、重复时间戳、`h < l`、非正价格、未对齐、未收盘、空序列

### 3.2 生成示例数据

```bash
python -m quantbt.cli make-sample-data --out data/sample_15m.csv \
    --bars 5000 --seed 42 --interval 15m --symbols "BTC/USDT,ETH/USDT"
python -m quantbt.cli backtest --config config/backtest.example.json \
    --data-path data/sample_15m.csv --strategy atr_breakout -o artifacts/csv_backtest
```

> 生成的 CSV 带 `synthetic=1`，**不是真实行情**，仅用于把流程跑通。

---

## 4. 配置

配置是 JSON，与内置默认值深度合并（策略 `params` 等自由字典整体替换，不会串味）。参考 `config/backtest.example.json`、`config/paper.example.json`。

```jsonc
{
  "run":   { "mode": "backtest", "symbols": ["BTC/USDT","ETH/USDT"],
             "interval": "15m", "start": "2025-01-01T00:00:00Z",
             "end": null, "output_dir": "artifacts/backtest" },
  "data":  { "source": "csv", "path": "data/sample_15m.csv", "seed": 42, "bars": 5000,
             "online": { "host": "data-api.binance.vision",
                         "path": "/api/v3/klines", "timeout": 10, "max_retries": 3 } },
  "strategy": { "name": "ema_trend",
                "params": { "fast": 12, "slow": 48, "use_adx_filter": true,
                            "adx_min": 20, "weight": 0.95 } },
  "cost":  { "initial_cash": 10000.0, "fee_taker_bps": 10.0, "fee_maker_bps": 10.0,
             "slippage_bps": 5.0, "min_notional": 10.0,
             "max_position_weight": 0.95, "allow_short": false,
             "fill_price": "next_open" },
  "research": {
    "walkforward": { "enabled": false, "train_bars": 1500, "oos_bars": 500,
                     "purge_bars": 50, "embargo_bars": 50 },
    "param_grid": {},
    "cost_stress": { "enabled": false, "multipliers": [0.5, 1.0, 2.0, 4.0] }
  },
  "paper": { "mode": "replay", "poll_seconds": 60, "max_bars": 200,
             "speed": 0.0, "output_dir": "artifacts/paper" }
}
```

**成本口径**：taker 10 bps 双边 + 滑点 5 bps（钳制在当根 bar 的 high/low 内）。这些是**研究假设参数**，不是交易所真实费率，实盘前必须按实际费率与盘口深度重新校准。`fee_maker_bps` 为 PRD §8 的预留字段；当前全部成交按 taker 市价单处理。

`start` / `end` 支持 ISO-8601（`Z` 或 `+00:00`）、`YYYYMMDD`、epoch 秒/毫秒。

---

## 5. 策略

```bash
python -m quantbt.cli list-strategies
```

| 策略 | 类型 | 默认参数要点 | warmup |
|---|---|---|---|
| `ema_trend` | 趋势 | fast=12 / slow=48 / ADX 过滤 | `slow + 20` |
| `bb_rsi_reversion` | 均值回归 | period=20 / k=2 / RSI(14) 超卖 32、退出 55 | `max(period, rsi_period) + 10` |
| `atr_breakout` | 波动突破 | Donchian 24/12 + ATR(14) 止损 2.5× | `max(窗口) + 5` |

自定义参数：

```bash
python -m quantbt.cli backtest --config config/backtest.example.json \
  --strategy ema_trend --params '{"fast":8,"slow":32,"use_adx_filter":false,"adx_min":20,"weight":0.8}'
```

策略契约（见 `quantbt/strategy/base.py`）：

- `on_bar(view)` 由基类持有，只把 `BarView`（物理裁剪到当前 bar）交给子类
- 信号是**目标仓位**（`LONG` / `FLAT` / `SHORT` + `target_weight`），不含价格、不含订单语义
- 预热期 `warmup_bars` 内只喂数据、返回 FLAT

开发新策略：继承 `Strategy`，实现 `_setup` / `_update` / `_signal`，并在 `quantbt/strategy/__init__.py` 注册。

---

## 6. 回测输出与研究工具

```bash
# Walk-forward：训练段选参数，OOS 段只评估，含 purge + embargo
python -m quantbt.cli backtest --config config/backtest.example.json --walk-forward

# 成本压力：0.5x / 1x / 2x / 4x 同时缩放手续费与滑点
python -m quantbt.cli backtest --config config/backtest.example.json --cost-stress

# 参数网格：笛卡尔积 + 按夏普排序 + 过拟合提示
python -m quantbt.cli backtest --config config/backtest.example.json \
  --grid '{"fast":[8,16],"slow":[48]}' --run-grid

# 多策略组合：加权均值 / 多数投票 + 子策略权益收益相关性
python -m quantbt.cli backtest --config config/backtest.example.json \
  --portfolio ema_trend,atr_breakout --portfolio-rule vote
```

报告含 15 项绩效指标（总收益、年化、波动率、夏普、Sortino、最大回撤、Calmar、胜率、盈亏比、交易数、手续费合计、平均持仓 bar 数、暴露时间占比、期末权益、bar 数），以及 F-20 交易盈亏分解（按 UTC 日/周/月、多空方向、标的）。

指标可由 `trades` 明细独立复算：`sum(net_pnl) + sum(fees) == sum(gross_pnl)`。

---

## 7. 实盘信号模拟（paper）

**不会下单、不需要 API Key、不连接账户。**

| 模式 | 命令 | 说明 |
|---|---|---|
| `replay` | `python -m quantbt.cli paper --config config/paper.example.json --replay` | 从 CSV/合成数据按时间戳逐根回放，离线、确定性，用于演示与回测一致性验证 |
| `live` | `python -m quantbt.cli paper --config config/paper.example.json --live --max-bars 200` | 轮询公开只读行情端点，只取已收盘 bar；`Ctrl+C` 优雅退出；断线重试与限流退避 |

输出：

- `artifacts/paper/signals.jsonl` — 每条信号含 UTC 时间、标的、方向、目标仓位、策略、原因、数据来源
- `artifacts/paper/positions.json` — **本地模拟**持仓快照
- `artifacts/paper/audit.log` — 启动横幅、行情请求、信号、安全断言
- `artifacts/paper/result.json` / `report.md` / `report.html` / `trades.csv` — 与回测同构的报告

三层安全锁：

1. **静态**：`quantbt/engine/safety.py` 对全仓 `.py` 做 AST 扫描，禁止下单调用、交易 SDK 导入、密钥环境变量读取、非 GET 请求
2. **网络**：`ReadOnlyHTTP` 只允许 GET + 白名单公开行情域名/路径
3. **运行时**：`SafetyGuard.assert_paper_only()` 在引擎启动时断言，任何越界抛 `TradingForbiddenError`

自检：

```bash
python -m quantbt.cli validate --config config/backtest.example.json --truncate-at 2500
# 输出 data_validation / static_safety_scan / truncate_replay / warmup_no_trade /
#       last_bar_unfilled / equity_identity 六项检查
```

`truncate_replay` 会把数据在时间 T 截断重跑，要求 T 之前的信号序列逐条一致（freqtrade `LookaheadAnalysis` 思路）。

---

## 8. 验收与返工

```bash
python scripts/run_acceptance.py
```

- 逐条执行 F-01~F-15（P0）、N-01~N-08、以及 P1 功能证据检查，共 25 项
- 每项都跑**真实命令 / 真实断言**并打印证据，不存在「跳过检查」或「硬编码 PASS」
- 任一 P0 FAIL → 退出码非 0，写 `artifacts/rework_list.md`，`docs/ACCEPTANCE.md` 标记整项目打回
- 修复后必须**全量重跑**（不允许只重跑失败项），每轮记录追加到验收报告历史章节

```bash
python -m unittest discover -s tests -v   # 全量用例（当前 208 个）
```

---

## 9. 常见问题

| 现象 | 处理 |
|---|---|
| 在线行情拉取失败 / 被墙 | 用 `--data-path` 指向本地 CSV，或 paper 用 `--replay`；在线端点失败会降级并写 audit.log |
| 回测没有交易 | 增大 `--bars`、调整策略参数（`--params`）、或换用 `atr_breakout`；检查 `warmup_bars` 是否超过数据长度 |
| 报告利润看起来很好 | 检查是否用了合成数据、是否只看了样本内、是否开了 `--walk-forward` 与 `--cost-stress` |
| Ctrl+C 后 paper 卡住 | `live` 模式在下一个 poll 周期退出；`poll_seconds` 默认 60，可调小 |
| 想接入真实历史数据 | 按 §3.2 的 CSV 格式导入，设置 `data.source=csv` 与 `data.path`，报告会记录来源 |

---

## 10. 遗留项（P1，不阻断交付）

- **F-19 可选 WebSocket 实时流**：零第三方依赖约束下未引入 wss 客户端；REST 只读轮询 + `replay` 已可完整跑通，网络不可用时自动回退。

---

## 11. 策略实验室（v1.1：可调参数 / 因子 / 系数）

```bash
python scripts/web_console.py --port 8765
# 浏览器打开 http://127.0.0.1:8765/ → 左侧「策略实验室」
```

### 11.1 可编辑项

| 分组 | 内容 |
|---|---|
| 策略 | `ema_trend` / `bb_rsi_reversion` / `atr_breakout` / `factor_combo`；切换后按 `param_schema` 自动生成参数表单并载入默认值 |
| 因子 | 6 个可插拔因子，勾选后展开可改周期、阈值、权重系数；`weighted` / `vote` / `any` 三种组合规则；开仓/平仓阈值 |
| 成本 | taker/maker 手续费、滑点、初始资金、单标的仓位上限、最小名义额、调仓阈值、多标的分配方式、成交参考价、允许做空 |
| 数据 | CSV 路径、标的、周期、合成 bar 数、walk-forward、成本压力、参数网格 JSON |
| 对比 | 「运行当前方案」「加入对比清单」「运行全部对比」，结果表按收益/夏普/回撤/交易数/手续费并排比较；网格结果按夏普排序 |

> **操作手册**：每个策略参数、每个因子参数、每个成本/仓位系数的完整定义（公式、默认值、取值范围、调参影响、组合规则、配方、排错）见 [`docs/LAB_MANUAL.md`](LAB_MANUAL.md)。实验室里点「📖 操作手册」可直接查阅，控制台「文档」页也有全文；另有带目录的排版版 `artifacts/lab_manual.html`。手册由 `python scripts/build_lab_manual.py` 从 `quantbt/param_docs.py` 与策略/因子注册表自动生成，改定义后需重新生成，测试与验收 F-23 会检查覆盖率。

### 11.2 因子目录

| 因子 | 说明 | 默认系数 |
|---|---|---|
| `ema_trend` | 快慢 EMA 差值归一化为趋势分数 | fast=12, slow=48, scale_pct=0.5 |
| `rsi_reversion` | 超卖买 / 超买卖 | period=14, oversold=32, overbought=68 |
| `bollinger` | 布林带 z-score 反向 | period=20, k=2.0 |
| `momentum` | ROC 动量 | period=20, scale_pct=2.0 |
| `donchian` | 通道突破（只读 prior window） | period=24 |
| `adx_gate` | 趋势强度门控，弱趋势整体降权，不产生方向 | period=14, adx_min=20, weak_multiplier=0.25 |

CLI 等价写法：

```bash
python -m quantbt.cli backtest --bars 2000 --strategy factor_combo \
  --params '{"factors":["rsi_reversion","bollinger"],"rule":"vote","entry_threshold":0.15,"weights":{"rsi_reversion":2.0},"factor_params":{"bollinger":{"k":1.5}}}' \
  --fee-bps 20 --slip-bps 8 --position-sizing equal_weight \
  --grid '{"entry_threshold":[0.1,0.3]}' --run-grid
```

### 11.3 调参相关缺陷（已修复并纳入验收 F-21/F-22/F-23）

| 编号 | 缺陷 | 修复 |
|---|---|---|
| D-08 | 2 标的各按「全组合权益 × 0.95」下单，产生 544 次现金不足拒单 | `cost.position_sizing=equal_weight` 按标的数均分 |
| D-09 | `fill_price=close` 用收盘价成交却把时间戳标在开盘 | `fill.ts = bar.close_time`，`fill_model=bar_next_close` |
| D-10 | 引擎不传 feed 无法运行 | 从配置自动构建数据源 |
| D-11 | 网格各组合共享同一 `config_hash` | 每组重算并输出 |
| D-12 | `--portfolio` 只写附录，主回测仍是单策略 | 主回测改用组合策略，meta 标注成分 |
| D-13 | 测试把「≥3 个策略」硬编码成「==3」 | 放宽为 `>=3` 并补充新策略校验 |

> 调仓阈值 `rebalance_threshold_bps` 越小，价格轻微波动就会触发调仓、手续费越高；参数网格里把它作为待优化参数是常见做法。

---

> **免责声明**：以上内容基于公开数据和量化分析，仅供参考，不构成投资建议。市场有风险，投资需谨慎。任何投资决策应结合个人风险承受能力、资金状况和投资目标独立判断，必要时咨询持牌专业机构。过往表现不预示未来收益。
