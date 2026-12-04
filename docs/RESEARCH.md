# 开源方案调研笔记（Research Notes）

> 调研日期：2026-11-29 · 调研范围：用户指定的 VeighNa / freqtrade + GitHub 与公开技术资料
> 用途：作为 `docs/PRD.md` 架构选型的依据。所有结论均来自下列来源，未使用任何行情数值。

## 1. 用户指定的两个参考项目

### 1.1 VeighNa (vn.py) — https://www.vnpy.com/portal/
- 定位：Python 开源量化交易**客户端/平台**，覆盖股票、期货、期权等，社区活跃（官网可见 2026 年 v4.5.0 更新日志）。
- 架构要点（借鉴）：
  - **Gateway 接口层**：交易接口、实时行情接口、历史数据接口采用同一接口原型，通过包装适配不同柜台 → 我们的 `DataFeed` / `ExecutionHandler` 抽象照此设计。
  - **模块化**：`vnpy_ctabacktester`（CTA 回测）、`vnpy_alpha`（多因子）、`BarGenerator`（K 线合成）、数据库/数据服务分离。
  - v4.5.0 更新中明确提到 `vnpy.alpha` 回测增加 `fill_price` 参数与 VWAP 撮合模式、`vnpy_portfoliostrategy` 分钟 K 线按完整分钟切片 → 印证「撮合价格可插拔」「分钟 K 线边界必须严格按完整分钟切分」两点。
- 不借鉴：桌面 GUI（PyQt）、CTP 柜台绑定、面向国内期货的合约规则。本项目面向 7×24 加密现货，不需要 GUI 与柜台 DLL。

### 1.2 freqtrade — https://github.com/freqtrade/freqtrade
- 定位：Python 3.12+ 开源**加密货币交易机器人**，含 backtesting / dry-run / hyperopt / FreqAI / WebUI，SQLite 持久化，ccxt 接交易所。
- 关键机制（借鉴）：
  - **策略接口三段式**：`populate_indicators` / `populate_entry_trend` / `populate_exit_trend`；`INTERFACE_VERSION = 3`；回调统一 `**kwargs` 保证前向兼容。
  - **同一策略对象跑回测和实盘**：Live 走 `analyze_pair` 读最后一行，Backtest 走 `ft_advise_signals` 全量计算，共用 `should_exit()` 决策核心。
  - **防前视「双保险」**：六列信号全部 `.shift(1)`（第 N 行承载第 N−1 根 K 线的信号），并且 `DataProvider._set_dataframe_max_index/date` 从物理上裁剪回调能读到的数据 → 本项目的 `VisibilityGuard` 直接照此实现。
  - **dry-run 模式**、`--timerange`、`--fee`（双边收取）、`--dry-run-wallet`、`--export trades/signals`、`--breakdown` 等 CLI 设计。
  - 官方文档明确：所有盈亏计算包含手续费；动态 pairlist 在回测中不可复现，应使用静态 pairlist。
- **明确不借鉴（已识别的缺陷）**：
  - 回测撮合是 `LOW <= rate <= HIGH` 的「触碰即全额成交」，**回测滑点恒为 0**；而 dry-run 走真实 L2 簿 —— 两种模式撮合模型不一致，属于不可接受的偏差。本项目要求 **backtest 与 paper 共用同一个 ExecutionHandler 与成本模型**。
  - 手续费取白名单第一个交易对的 `max(taker, maker)` 单一标量套用到所有订单。
  - 无原生 walk-forward / purged CV。
  - 官方提供了 `LookaheadAnalysis`（截断区间重跑 + `DataFrame.compare()` 定位泄露列）和 `RecursiveAnalysis`（变动 startup_candle_count 找不收敛指标）两个泄露检测 CLI —— 这个思路本项目以 `validate` 子命令实现。

## 2. 更广泛的框架对比（GitHub / 公开资料）

来源：
- `trident-trading` 的 11 仓库源码级 teardown（2026-08，https://github.com/niteshkumargupta/trident-trading/raw/refs/heads/main/docs/TEARDOWN.md）
- BacktestScore《Best Python Backtesting Libraries (2026)》(https://www.backtestscore.com/best/python-library)
- ai-quant-book《量化开源框架对比》(GitHub)
- Freqtrade 官方 Backtesting 文档 (https://www.freqtrade.io/en/stable/backtesting/)

| 框架 | 回测范式 | 值得借鉴 | 不适合本项目的原因 |
|---|---|---|---|
| **LEAN (QuantConnect)** | 事件驱动 | **Handler-swap**：切换 5 个 handler（setup/transaction/real-time/data-feed/result）即可让同一份策略代码从回测变实盘；`SubscriptionData.Create` 把 `EmitTimeUtc` 设为**区间结束时刻**，从结构上消除前视 | C# 为主、本地部署重 |
| **Backtrader** | 事件驱动 | 市价单默认**下一根 bar open 成交**；`_slip_up/_slip_down` 把滑点**钳制在 bar 的 high/low 内**；`Position.update()` 干净地拆分反向单 | 2023 年后停更、无加密、纯 Python 慢 |
| **Jesse** | 事件驱动 + 日内切分 | **warmup 作为一等输入**（预先注入 K 线但不执行策略），保证回测第 0 根与实盘会话一致；intra-bar candle splitting | 实盘插件闭源、强依赖 Postgres/Rust |
| **VectorBT** | 向量化 | 指标/参数网格作为数据、38 字段订单日志、Numba 极速 | 无实盘路径、无订单生命周期、参数网格吃内存 |
| **NautilusTrader** | 事件驱动 | 事件顺序严谨、可对接实盘 | Rust 核心、依赖重、学习曲线陡 |
| **Hummingbot / CCXT** | 连接层 | CCXT 统一 OHLCV schema；公开市场数据端点无需 API Key | 做市为主，回测是第二套实现 |
| **Backtesting.py / Zipline-Reloaded** | 单标的 / 因子 | API 极简 / 事件引擎成熟 | 单标的、无加密实盘 |
| **FinRL / TradeMaster** | RL 环境 | 机制切换（regime）条件下评估 | `ffill().bfill()` 造成前视、dropna 造成幸存者偏差，反面教材 |

**选型结论**：自建轻量事件驱动引擎，采用 LEAN 的 handler-swap + freqtrade 的策略接口与防前视双保险 + Backtrader 的 next-open 成交与滑点钳制 + Jesse 的 warmup 一等公民 + vnpy 的接口分层。**不使用任何现成框架作为运行时依赖**，保证零依赖、可审计、可控。

## 3. 数据与实盘信号接口

来源：币安开发者平台公开文档
- https://developers.binance.com/legacy-docs/zh-CN/binance-spot-api-docs/rest-api/market-data-endpoints
- https://developers.binance.com/legacy-docs/binance-spot-api-docs/faqs/market_data_only

要点：
- `GET /api/v3/klines` 为**公开只读**端点，无需 API Key；参数 `symbol` / `interval` / `startTime` / `endTime` / `limit`（默认 500，最大 1000）。
- 支持 `1m, 3m, 5m, 15m, 30m, 1h, ...`；`startTime` / `endTime` 一律按 **UTC** 解释。
- 官方提供**纯行情域名** `https://data-api.binance.vision`（REST）与 `wss://data-stream.binance.vision`（WebSocket），**不提供用户数据流 / 下单能力** → 本项目 paper 模式的网络白名单只放行这一类纯行情域名，从网络层杜绝真实交易。
- 返回数组最后一根通常是**未走完的 K 线**，必须丢弃后才能做收盘信号判断（本项目 `is_closed` 校验）。
- 权重 2/次，6000 weight/min/IP；429 需按 `Retry-After` 退避，连续触发升级为 418 封禁 → 本项目默认 15m 轮询间隔远低于限流，并实现退避。
- 历史归档：`https://data.binance.vision/data/spot/monthly/klines/<SYMBOL>/<interval>/...zip` 可离线取数（本项目只提供 CSV 导入，不自动下载归档）。

## 4. 关键工程约束（由调研推导，写入 PRD）

1. **单一策略代码路径**：backtest / paper 只换 handler，不复制策略逻辑（LEAN + freqtrade）。
2. **回测/纸盘同一撮合与成本模型**：修掉 freqtrade 的 dry-run 与 backtest 偏差。
3. **结构性防前视**：`emit_ts = bar.close_time`；策略只能读 `ts <= emit_ts` 的数据；信号 `.shift(1)` 等价地落到 next-open 成交；提供自动化泄露检测。
4. **信号在 bar 收盘确认、下一根 bar open 成交**，滑点钳制在该 bar 的 high/low 内（Backtrader）。
5. **warmup 预热条数**由策略声明，预热期只喂数据不下单（Jesse）。
6. **所有时间统一 UTC**，K 线按完整分钟切片（vnpy v4.5.0）。
7. **样本外 walk-forward + purge/embargo**，禁止用全样本调参后报全样本收益（freqtrade 缺失项）。
8. **零真实交易**：不引入任何下单 SDK、不读取 API Key、网络白名单仅公开行情端点、运行时安全断言 + 审计日志。
9. **禁止编造行情数据**：系统内置生成器产出的数据必须显式标注 `synthetic=True`，不得冒充 BTC/ETH 真实历史；真实行情一律来自用户 CSV 或在线只读端点，并附来源与时间戳。
10. **零第三方运行时依赖**：本机 pip 源不可用（pandas / pytest / requests 均无法安装），核心引擎仅用 Python 标准库，测试用 `unittest`。

## 5. 关于「15 分钟高频」

15m 在行业口径属**日内中频**（每天 96 根 bar），并非真正 HFT（毫秒/微秒级、需 L2 逐笔与队列模型）。本系统支持 `1m / 5m / 15m / 30m / 1h` 可配置，默认 15m；撮合采用 bar 级近似并在报告中标注保真度 `BAR_APPROX`，不做逐笔队列模拟。这一点在 PRD 中显式说明，避免把 bar 级回测结论误当作 HFT 结论。
