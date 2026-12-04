# 产品需求文档（PRD）

| 项目 | 内容 |
|---|---|
| 项目名称 | **CryptoQuant Sim**（暂定）— BTC/ETH 分钟级量化回测与实盘信号模拟系统 |
| 版本 | v1.1（§13 增量：可调参数 / 因子 / 策略实验室与缺陷修复） |
| 日期 | 2026-11-29 |
| 状态 | **已定稿，作为代码验收唯一基准** |
| 关联文档 | `docs/RESEARCH.md`（调研）、`docs/ACCEPTANCE.md`（验收报告）、`docs/USAGE.md`（使用说明）、`docs/DATA_SOURCES.md`（数据源可靠性） |

---

## 1. 背景与目标

用户需要一个**能真正跑起来**的量化研究闭环：

1. 面向 **BTC / ETH 加密市场**，做 **15 分钟级别**（并可配置 1m/5m/30m/1h）的策略回测；
2. 借鉴 VeighNa（vn.py）与 freqtrade 的工程实践（详见 `docs/RESEARCH.md`）；
3. 回测通过后的同一套项目，能接到**真实市场行情跑一段时间的模拟盘** —— **只产生模拟信号与模拟持仓，绝不产生任何真实交易**；
4. 交付前必须过一道**代码验收**：先有本 PRD，逐条核对 PRD 重要功能，**未做到就打回返工，循环直到系统做出来**。

### 1.1 一句话产品定义

> 一套策略代码、一个撮合与成本模型、两个运行模式（历史回测 / 实盘只读信号），全程零真实下单。

### 1.2 成功标准

- `python -m quantbt.cli backtest --config config/backtest.example.json` 能在**纯净 Python 3.10+ 环境（零第三方依赖）**下直接跑出回测报告；
- `python -m quantbt.cli paper --config config/paper.example.json --replay` 能用同一策略在真实行情（或离线回放行情）上持续输出信号、模拟持仓与信号日志，且**静态与运行时双重保证零下单**；
- `python scripts/run_acceptance.py` 输出逐条验收结论，**所有 P0 项 PASS**，否则退出码非 0 并生成返工清单。

### 1.3 口径澄清（重要）

- **「15 分钟高频」**：15m 每天 96 根 bar，行业口径属**日内中频**，不是毫秒级 HFT。系统按 bar 级事件驱动实现，撮合保真度标注为 `BAR_APPROX`，报告需显式提示：bar 级回测不能替代逐笔/L2 队列级的高频结论。
- **「实盘测试」**：本项目的实盘 = **接入真实只读行情 + 本地模拟撮合（paper / dry-run）**，不下单、不持仓于交易所、不需要 API Key。
- **数据真实性**：内置生成器产出的是**合成数据（synthetic）**，仅用于功能与自测，禁止表述为 BTC/ETH 真实历史行情。真实行情只能来自用户导入的 CSV 或在线公开只读端点，并记录来源 + 时间戳。

---

## 2. 范围

### 2.1 In Scope

- 数据层：CSV 导入、合成数据生成、在线公开只读 K 线拉取（含失败降级）、数据质量校验。
- 引擎：事件驱动回测循环、模拟撮合、手续费/滑点、资金与仓位、逐 bar 权益曲线。
- 策略：策略基类 + 参数化注册表 + ≥3 个 15m 可用策略 + 预热期（warmup）。
- 研究工具：绩效指标、walk-forward 样本外切分、参数网格、成本压力测试。
- 实盘信号：只读行情轮询 / 离线回放、信号日志、模拟持仓快照、**安全锁**。
- 交付：CLI、JSON 配置、JSON + Markdown + HTML 报告、`unittest` 测试、验收脚本。

### 2.2 Out of Scope（明确不做）

- ❌ 任何真实下单、撤单、账户查询、API Key 读取、私钥/签名逻辑。
- ❌ 合约资金费率、强平、逐仓/全仓保证金、杠杆（现货 long-only + 可选模拟做空，仅用于研究）。
- ❌ 逐笔/L2 订单簿队列模型、延迟模型、真实 HFT。
- ❌ FreqAI 式机器学习、Web UI、桌面 GUI、数据库持久化（用 JSON/CSV 文件足够）。
- ❌ 多交易所套利、链上数据。

---

## 3. 数据契约

### 3.1 Bar（K 线）

| 字段 | 类型 | 说明 |
|---|---|---|
| `symbol` | str | `BTC/USDT`、`ETH/USDT` |
| `open_time` | int | **UTC 毫秒时间戳**，K 线区间起点（含） |
| `close_time` | int | UTC 毫秒，区间终点（不含），`= open_time + interval_ms - 1` |
| `emit_ts` | int | **= close_time**，事件可见时刻（LEAN 做法），策略此时才允许看到该 bar |
| `o/h/l/c/v` | float | 开/高/低/收/成交量 |
| `is_closed` | bool | 是否为已走完的 K 线；未走完的 bar **必须丢弃**，不得用于信号 |
| `source` | str | 数据来源标识，如 `csv:path` / `synthetic:seed=42` / `binance:data-api.binance.vision` |

约束：`h >= max(o,c)`、`l <= min(o,c)`、`h >= l`、`o,h,l,c > 0`、`v >= 0`、时间严格递增且无重复、K 线按完整分钟切片（对齐 UTC 00:00）。

### 3.2 数据源三选（F-01）

| 源 | 用途 | 真实性标注 |
|---|---|---|
| `csv` | 用户自有/交易所归档历史数据 | 真实（来源由用户提供，报告记录路径与行数） |
| `synthetic` | 无数据时的功能验证、单元测试、演示 | **强制 `synthetic=True`**，报告红字标注，禁止用于投资结论 |
| `binance`（在线只读） | 拉取公开 `GET /api/v3/klines` | 真实，记录域名、请求时间、条数；失败自动降级为 CSV/回放并告警 |

### 3.3 时间

**全链路统一 UTC**。配置中的起止时间按 UTC 解析；报告同时给出 UTC 与北京时间（UTC+8）便于阅读。

### 3.4 防前视偏差（F-06，最高优先级红线）

1. `VisibilityGuard` 在每根 bar 上把策略可见数据**物理裁剪**到 `index <= current_index`（freqtrade `DataProvider` 做法）。
2. 策略只在 bar **收盘后**（`emit_ts`）产出信号；信号落到 **下一根 bar 的 open** 成交（等价 freqtrade `.shift(1)`，同时对齐 Backtrader 的 next-open fill）。
3. 指标计算只允许使用当前及历史 bar；提供 `validate` 子命令做**截断重放检测**：把数据在时间 T 截断重跑，T 之前的信号序列必须逐条一致（freqtrade `LookaheadAnalysis` 思路）。
4. 预热期 `warmup_bars` 内只喂数据、不下单（Jesse 做法）。
5. 任何一条不满足 → 验收直接判 FAIL，整项目打回。

---

## 4. 用户故事

| ID | 角色 | 故事 |
|---|---|---|
| US-1 | 量化研究者 | 我想导入 BTC/USDT 15m 历史 CSV，跑一个 EMA 趋势策略，看到收益/夏普/最大回撤/交易明细报告。 |
| US-2 | 量化研究者 | 我想知道策略是不是过拟合，所以要做 walk-forward 样本外验证和不同手续费/滑点下的压力测试。 |
| US-3 | 量化研究者 | 我不想在没有数据时干等，所以系统能生成**明确标注为合成的**数据先把流程跑通。 |
| US-4 | 交易员 | 回测通过后，我想让**同一份策略**接真实行情跑一周，只看信号和模拟持仓，**绝对不能下单**。 |
| US-5 | 风控/审阅者 | 我要能一键证明系统里没有任何下单代码路径、没有读取密钥、网络只连公开行情域名。 |
| US-6 | 代码验收者 | 我要逐条看到 PRD 每项需求的验证证据，任何 P0 未达标就打回返工。 |

---

## 5. 功能需求与验收标准

> 优先级：**P0 = 必须实现且必须通过，任一 FAIL 即打回返工**；P1 = 重要，未完成时需在验收报告列为遗留项（不阻断交付，但需用户知情）；P2 = 规划。
> 验收方式：`A`=自动化测试断言，`M`=人工/静态审查，`E`=端到端命令实跑，`S`=安全审查。

### 5.1 P0 需求

| ID | 需求 | 验收标准（AC） | 方式 |
|---|---|---|---|
| **F-01** | 数据层：CSV / 合成 / 在线只读三种源 + 质量校验 | AC-01：三种源均能产出合规 Bar 列表；缺列、乱序、重复时间戳、h<l、未收盘 bar 均被拒绝并给出明确错误；合成源 `synthetic=True` 且报告可见 | A+E |
| **F-02** | 事件驱动回测引擎 | AC-02：逐 bar 推进；信号在 N 收盘产生、在 N+1 open 成交；多标的按时间对齐；10 万 bar 回测耗时 < 30s；相同输入两次运行结果**完全一致** | A+E |
| **F-03** | 撮合与成本模型 | AC-03：市价单按 next-open 成交；滑点以 bps 施加且**钳制在该 bar high/low 内**；taker/maker 手续费双边收取；资金不足拒单；最小名义额校验；成本可在配置中调整 | A |
| **F-04** | 组合/仓位与权益曲线 | AC-04：支持多标的、每标的单仓、仓位加总与逐 bar mark-to-market；权益曲线长度=bar 数；现金/持仓/权益恒等式 `equity = cash + Σ(pos × close)` 每根 bar 成立 | A |
| **F-05** | 绩效指标 | AC-05：输出总收益、年化收益、波动率、夏普、Sortino、最大回撤、Calmar、胜率、盈亏比、交易数、手续费合计、平均持仓时长、暴露时间占比；且指标可由交易明细独立复算 | A |
| **F-06** | **防前视偏差** | AC-06：① 策略看不到未来 bar（构造「未来数据篡改」探针，信号必须不变）；② 截断重放一致性；③ 预热期无成交；④ 最后一根 bar 的信号不产生成交（无未来 bar 可成交） | A+M |
| **F-07** | 策略库 ≥3 个 | AC-07：`ema_trend`（趋势）、`bb_rsi_reversion`（均值回归）、`atr_breakout`（波动突破）三个策略均可通过配置实例化，参数化、声明 `warmup_bars`，且各自在样本数据上能产生 ≥1 笔交易 | A+E |
| **F-08** | Walk-forward 样本外 | AC-08：按 train/oos 窗口滚动切分，支持 `purge_bars` 与 `embargo_bars`；输出每个 fold 的 IS/OOS 指标与汇总，且 OOS 段不参与参数选择 | A |
| **F-09** | **实盘信号模拟（paper）** | AC-09：`paper` 模式接只读行情（`live` 轮询 / `replay` 离线回放），复用**同一个策略类与同一个 ExecutionHandler**；输出信号日志、模拟持仓、权益快照，可持续运行并优雅退出（Ctrl+C/最大 bar 数） | A+E |
| **F-10** | **零真实交易安全锁** | AC-10：① 全仓库静态扫描无 `create_order`/`place_order`/下单 SDK/API Key 读取；② 网络白名单仅公开行情域名，且只用 GET；③ 运行时 `SafetyGuard` 断言 + 启动横幅 + 审计日志；④ 任何越界调用抛 `TradingForbiddenError` | S+A+M |
| **F-11** | CLI | AC-11：`backtest` / `paper` / `validate` / `list-strategies` / `make-sample-data` 五个子命令可用，`--help` 正常，非法参数清晰报错 | E |
| **F-12** | 配置与报告 | AC-12：JSON 配置驱动（含 schema 校验）；输出 `result.json`、`report.md`、`report.html`（含权益曲线与回撤图，纯 SVG 无外部依赖）、`trades.csv`、`signals.jsonl` | A+E |
| **F-13** | 自动化测试 | AC-13：`python -m unittest discover -s tests -v` 全部通过，用例数 ≥ 25，覆盖数据/撮合/成本/指标/防前视/策略/安全/paper 一致性 | A |
| **F-14** | 回测 ↔ paper 信号一致性 | AC-14：同一策略 + 同一段数据，backtest 与 `paper --replay` 产出的**信号序列逐条一致**（时间戳、方向、目标仓位） | A |
| **F-15** | 验收与返工机制 | AC-15：`scripts/run_acceptance.py` 逐条输出 F-01~F-15 的 PASS/FAIL 与证据，写入 `docs/ACCEPTANCE.md`；存在任一 P0 FAIL 时退出码非 0 并生成 `artifacts/rework_list.md` | E |

### 5.2 P1 需求

| ID | 需求 | 验收标准 |
|---|---|---|
| F-16 | 参数网格搜索 | 对策略参数做笛卡尔网格，输出各组合指标与最优（按 OOS 夏普），并标注过拟合风险 |
| F-17 | 成本压力测试 | 手续费/滑点按 0.5× / 1× / 2× / 4× 重跑，输出收益衰减曲线 |
| F-18 | 多策略组合 | 多策略信号加权/投票，输出组合权益与策略相关性 |
| F-19 | 可选 WebSocket 实时流 | `wss://data-stream.binance.vision` 只读订阅（不可用时自动回退 REST 轮询） |
| F-20 | 交易明细导出与分解 | 按日/周/月、按多空、按标的分解盈亏 |

### 5.3 P2（规划，不验收）

资金费率与合约保证金模型、Web 仪表盘、机器学习信号、逐笔/L2 撮合、更多交易所适配。

---

## 6. 非功能需求

| ID | 要求 | 验收 |
|---|---|---|
| N-01 | **零第三方运行时依赖**：仅 Python 标准库（本机 pip 源不可用，已实测 pandas/pytest/requests 无法安装） | 在隔离环境 `python -S`（禁用 site-packages）下 CLI 可运行 |
| N-02 | **确定性**：相同输入 + 相同配置 → 字节级一致的结果 JSON（去掉生成时间字段后） | 自动断言 |
| N-03 | **性能**：10 万 bar × 2 标的回测 < 30s（本机 Python 3.13） | 计时 |
| N-04 | **安全**：零下单、零密钥、网络只读白名单 | 静态扫描 + 运行时断言 |
| N-05 | **可追溯**：每份报告标注数据来源、数据源类型（真实/合成）、UTC 时间范围、配置哈希 | 报告元信息 |
| N-06 | **时区**：全链路 UTC，展示层可转 UTC+8 | 用例 |
| N-07 | **可读**：模块分层清晰、类型注解、docstring、无循环依赖 | 人工审查 |
| N-08 | **免责声明**：所有含策略表现的输出末尾附固定免责声明文案 | 报告检查 |

---

## 7. 系统架构

```
                        ┌──────────────────────────────┐
                        │         quantbt.cli          │
                        │  backtest / paper / validate │
                        └───────────────┬──────────────┘
                                        │ Config (JSON + schema)
      ┌───────────────────────────────┼───────────────────────────────┐
      ▼                               ▼                               ▼
┌───────────┐                ┌───────────────┐                ┌──────────────┐
│ DataFeed  │                │   Strategy    │                │  Reporter    │
│ csv       │  Bar(emit_ts)  │  base / 3 策略 │  Signal(s)    │ json/md/html │
│ synthetic │ ─────────────► │  warmup       │ ─────────────► │ trades.csv   │
│ binance   │  VisibilityGuard│  on_bar()    │               │ signals.jsonl│
│ (只读)    │                │               │                └──────────────┘
└───────────┘                └───────┬───────┘                        ▲
      │                              │                               │
      │         ┌────────────────────┴────────────────────┐         │
      └───────► │        Engine (handler-swap)            │ ────────┘
                │  BacktestEngine      PaperEngine        │
                │  ── 共用 ExecutionHandler / SimBroker ── │
                │  fill: next-open + clamped slippage     │
                │  fee: taker/maker, 双边                 │
                │  Portfolio + EquityCurve + Metrics      │
                └────────────────┬───────────────────────┘
                                 │
                     ┌───────────▼────────────┐
                     │      SafetyGuard       │
                     │ 零下单断言 / 网络白名单 │
                     │ 审计日志 / 静态自检     │
                     └────────────────────────┘
```

### 7.1 分层与目录

| 路径 | 职责 |
|---|---|
| `quantbt/core/` | `models.py`（Bar/Signal/Order/Fill/Trade/Position/EquityPoint）、`config.py`（加载+schema 校验）、`utils.py`（UTC、interval 解析、哈希） |
| `quantbt/data/` | `base.py`（DataFeed ABC）、`csv_feed.py`、`synthetic.py`、`binance.py`（urllib + 白名单）、`validate.py` |
| `quantbt/indicators.py` | 纯标准库实现 EMA/SMA/RSI/ATR/Bollinger/ROC/ADX/标准差，均支持增量式 |
| `quantbt/strategy/` | `base.py`（Strategy ABC + warmup + 可见性）、三个策略、`registry.py` |
| `quantbt/engine/` | `broker.py`（SimBroker 撮合/成本/仓位）、`backtest.py`、`paper.py`、`handlers.py`、`safety.py`、`walkforward.py` |
| `quantbt/metrics.py` | 全部绩效指标 + 独立复算函数 |
| `quantbt/report.py` | JSON / Markdown / HTML(SVG) / CSV / JSONL 输出 |
| `quantbt/cli.py` | 五个子命令 |
| `tests/` | `unittest` 用例（≥25） |
| `scripts/run_acceptance.py` | PRD 逐条验收 |
| `config/`、`data/`、`artifacts/`、`docs/` | 配置、数据、产物、文档 |

### 7.2 关键接口（契约）

```python
class DataFeed(ABC):
    def load(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> list[Bar]: ...

class Strategy(ABC):
    name: str
    warmup_bars: int
    def prepare(self, bars: list[Bar]) -> None: ...            # 只喂历史，可算指标
    def on_bar(self, visible: list[Bar], i: int) -> Signal: ... # visible 已被物理裁剪

class ExecutionHandler(ABC):
    def submit(self, order: Order, bar: Bar) -> Fill | None: ...  # 回测与 paper 共用

class Engine(ABC):
    def run(self) -> RunResult: ...
```

`Signal` 字段：`ts`（emit_ts）、`symbol`、`direction`（`LONG`/`FLAT`/`SHORT`）、`target_weight`（0~1）、`reason`、`strategy`、`confidence`。**信号只表达目标仓位，不含价格、不含订单语义**，由 Engine 决定是否在 next-open 转成订单。

---

## 8. 撮合与成本规格（可配置，默认值）

| 参数 | 默认 | 说明 |
|---|---|---|
| `initial_cash` | 10,000 USDT | 起始资金 |
| `fee_taker_bps` | 10 (0.10%) | 主动成交手续费，双边 |
| `fee_maker_bps` | 10 (0.10%) | 被动成交手续费（预留） |
| `slippage_bps` | 5 (0.05%) | 按成交方向施加，结果**钳制在 [bar.low, bar.high]** |
| `min_notional` | 10 USDT | 小于该名义额的订单拒绝 |
| `max_position_weight` | 0.95 | 单标的仓位上限（占权益） |
| `allow_short` | false | 现货默认只做多 |
| `fill_price` | `next_open` | 可选 `close`（诊断用，报告需标注） |

> 手续费与滑点均为**研究假设参数**，不是任何交易所的真实费率；报告须标注「成本为配置假设，实盘需按交易所实际费率与盘口深度重新校准」。

---

## 9. 实盘信号模式规格（F-09 / F-10）

### 9.1 两种行情来源

| 模式 | 说明 |
|---|---|
| `live` | 轮询 `https://data-api.binance.vision/api/v3/klines`（公开只读、无需 API Key），只取 `is_closed=True` 的 bar；限流退避；断线重试 |
| `replay` | 从 CSV 按时间戳逐根回放，可 `--speed` 加速；**用于离线演示与 F-14 一致性验证** |

### 9.2 输出

- `artifacts/paper/signals.jsonl`：每条信号一行，含 UTC 时间、标的、方向、目标仓位、策略、原因、数据来源。
- `artifacts/paper/positions.json`：模拟持仓快照（仅本地文件）。
- `artifacts/paper/audit.log`：启动横幅、每次行情请求、每次信号、安全断言结果。
- 控制台：每根 bar 打印一行摘要。

### 9.3 安全锁（三层）

1. **静态层**：仓库内不存在下单关键字/SDK/密钥读取；`scripts/run_acceptance.py` 扫描并断言。
2. **网络层**：`ReadOnlyHTTP` 只允许 GET，域名白名单精确到公开行情域名，其他一律抛异常；不读取任何环境变量中的 API Key。
3. **运行时层**：`SafetyGuard.assert_paper_only()` 在 Engine 启动时执行；`TradingForbiddenError` 兜底；启动横幅明确写 `MODE=PAPER / NO REAL ORDERS`。

---

## 10. 验收与返工机制（核心流程）

```
PRD 定稿 ──► 开发 ──► scripts/run_acceptance.py
                            │
              ┌─────────────┴─────────────┐
              │                           │
        P0 全部 PASS                 任一 P0 FAIL
              │                           │
              ▼                           ▼
      docs/ACCEPTANCE.md        artifacts/rework_list.md
      标记「验收通过」          （列出缺陷 ID / 证据 / 修复要求）
              │                           │
              ▼                           ▼
           交付                打回返工 ──► 修复 ──► 重新全量验收
                                    ▲                │
                                    └────────────────┘
                              （循环直到 P0 全绿）
```

**打回规则（硬性）**：
1. 任一 **P0 需求** 未实现、实现不完整、或对应 AC 自动化断言失败 → **整个项目打回**，不允许「部分交付」。
2. 验收必须**全量重跑**，不允许只重跑失败项（防止修复引入回归）。
3. 每次验收生成一份带时间戳的记录，保留在 `docs/ACCEPTANCE.md` 的历史章节，返工次数如实记录。
4. P1 未完成时必须在验收报告中列为「遗留项」并获得用户知情，不得静默省略。
5. 验收脚本自身不得通过「跳过检查」「硬编码 PASS」的方式通过；`scripts/run_acceptance.py` 的每条判定都要有真实命令/断言输出作为证据。

---

## 11. 风险与规避

| 风险 | 规避措施 |
|---|---|
| 过拟合 / 数据挖掘偏差 | 强制 walk-forward + purge/embargo；参数网格按 OOS 选；报告标注样本量 |
| 回测收益虚高 | 双边手续费 + 滑点 + next-open 成交；成本压力测试（F-17） |
| 前视偏差 | 结构性 `emit_ts` + 可见性裁剪 + 截断重放检测（F-06） |
| bar 级撮合不等于真实成交 | 报告标注 `BAR_APPROX`，明确 15m 非 HFT |
| 网络不可用 / 域名被墙 | 三数据源可降级，`replay` 离线可完整跑通，零依赖 |
| 合成数据被误当真实行情 | 强制 `synthetic=True` 标记，报告醒目提示 |
| 误触真实交易 | 三层安全锁（F-10） |
| 时区错乱 | 全链路 UTC 毫秒，展示层才转 UTC+8 |

---

## 12. 里程碑

| # | 里程碑 | 产出 |
|---|---|---|
| M1 | 调研 + PRD | `docs/RESEARCH.md`、`docs/PRD.md` ✅ |
| M2 | 核心引擎 + 数据层 + 指标 | `quantbt/core`、`quantbt/data`、`quantbt/indicators.py` |
| M3 | 撮合/组合/绩效/报告 + 策略库 | `quantbt/engine`、`quantbt/metrics.py`、`quantbt/report.py`、`quantbt/strategy` |
| M4 | paper 模式 + 安全锁 + CLI + 配置 | `quantbt/engine/paper.py`、`safety.py`、`cli.py`、`config/` |
| M5 | 测试用例 + 验收脚本 + 文档 | `tests/`、`scripts/run_acceptance.py`、`docs/USAGE.md`、`README.md` |
| M6 | **代码验收（可多轮返工）** | `docs/ACCEPTANCE.md`、`artifacts/` 产物、返工记录 |

---

## 13. 增量需求 v1.1：可调参数 / 因子 / 策略实验室（P0）

> 用户后续要求：「可以调整参数、系数、因子、策略的回测系统，打开后能用不同系统因子直接做回测，并修复测试暴露的 bug」。本节与 F-01~F-15 同为**唯一验收基准**，对应 `check_F21` / `check_F22` / `check_F23`。

### F-21 可调参数、系数、因子与策略（P0）

| 编号 | 需求 | 验收标准 |
|---|---|---|
| F-21.1 | 策略参数可任意覆盖（配置 / CLI `--params` / 控制台表单） | 同一份数据下，仅改变 `fast/slow` 必须改变成交数或收益；非法参数被 `StrategyError` 拒绝 |
| F-21.2 | 成本系数可调 | `fee_taker_bps / fee_maker_bps / slippage_bps / initial_cash / min_notional / max_position_weight / rebalance_threshold_bps / position_sizing / fill_price / allow_short` 全部有 CLI 与控制台入口；提高费率必须提高 `total_fees` |
| F-21.3 | 可插拔因子库 ≥ 6 个 | `ema_trend / rsi_reversion / bollinger / momentum / donchian / adx_gate`，机器可读目录含默认参数、标签、门控标记 |
| F-21.4 | 因子可组合 | 支持勾选子集、每个因子的周期/阈值、权重系数、`weighted / vote / any` 三种组合规则、开仓/平仓阈值；不同配置必须产生不同结果 |
| F-21.5 | 因子防前视 | 所有因子增量式；通道类必须先读 prior window 再 update；策略继承统一 `BarView` 裁剪 |
| F-21.6 | 策略库可扩展 | 注册新策略不得被「恰好 N 个策略」的断言打回；`list_strategies()` 输出 `param_schema` 供表单动态生成 |

### F-22 已测出缺陷的修复（P0）

| 编号 | 缺陷 | 修复与验收标准 |
|---|---|---|
| D-08 | **多标的资金超配**：2 标的 × `weight 0.95` 各自按全组合权益下单，产生 544 次 `insufficient cash` 拒单，结果严重失真 | 新增 `cost.position_sizing`，默认 `equal_weight` 按标的数均分；验收要求 `equal_weight` 拒单 = 0 且 `per_symbol` 仍有拒单；单标的时两者结果一致 |
| D-09 | `fill_price=close` 用收盘价成交却把 `fill.ts` 标在 bar 开盘 | `fill.ts` 改为 `bar.close_time`，`fill_model` 标记为 `bar_next_close` |
| D-10 | `BacktestEngine` 不传 `feed` 直接报错，配置无法自举 | 从 `cfg` 自动 `build_feed()` |
| D-11 | 参数网格每个组合共享同一 `config_hash`，结果不可追溯 | 每组重算 hash 并在网格结果中输出 |
| D-12 | `--portfolio` 只写研究附录，主回测仍跑单策略且 meta 误导 | 主回测改用 `PortfolioStrategy`，meta 标注 `portfolio` 及成分 |
| D-13 | 测试/验收把 PRD 的「≥ 3 个策略」硬编码成「== 3 个」 | 改为 `>= 3`，并追加对新策略的校验 |

### F-23 策略实验室（P0）

| 编号 | 需求 | 验收标准 |
|---|---|---|
| F-23.1 | 可视化参数编辑器 | 按 `param_schema` 动态生成；切换策略自动载入默认值；因子卡片可勾选、展开编辑系数 |
| F-23.2 | 成本与数据面板 | 10 个成本系数 + 标的/周期/bar 数/CSV 路径可编辑 |
| F-23.3 | 一键回测与多方案对比 | 「运行当前方案」「加入对比清单」「运行全部对比」；结果表含收益/夏普/回撤/交易数/手续费/运行 ID |
| F-23.4 | 参数网格结果展示 | `--grid --run-grid` 结果按夏普排序，失败组合显示原因 |
| F-23.5 | 参数映射可验证 | 命令构造抽为纯函数 `build_backtest_command(body, run_id)`，验收逐项核对所有 knob 都进入 CLI；非法策略在构造命令前被拒绝 |
| F-23.6 | 离线可用 | `artifacts/console.html` 单文件快照，数据内嵌，无需服务 |
| F-23.7 | 操作手册与字段定义 | 每个策略参数、每个因子参数、每个成本系数都须有机器可读定义（定义、公式、默认值、取值范围、调参影响）；由 `scripts/build_lab_manual.py` 生成 `docs/LAB_MANUAL.md` 与 `artifacts/lab_manual.html`；实验室提供「📖 操作手册」入口、表单内联显示定义、离线快照内嵌手册全文；验收与自动化测试检查覆盖率与产物同步 |

> 打回规则不变：F-21 / F-22 / F-23 任一 P0 未达标即整体打回返工，修复后全量重跑。

---

## 14. 免责声明

> **免责声明**：以上内容基于公开数据和量化分析，仅供参考，不构成投资建议。市场有风险，投资需谨慎。任何投资决策应结合个人风险承受能力、资金状况和投资目标独立判断，必要时咨询持牌专业机构。过往表现不预示未来收益。

（本免责声明为固定文案，所有含策略表现输出的报告末尾必须原样附带。）
