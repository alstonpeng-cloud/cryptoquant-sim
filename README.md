# CryptoQuant Sim — BTC/ETH 15 分钟量化回测 + 实盘信号模拟

一套策略代码、一个撮合与成本模型、两个运行模式（历史回测 / 实盘只读信号），**全程零真实下单**。

- 面向 `BTC/USDT`、`ETH/USDT`，默认 15m（可配 1m/5m/30m/1h/…）
- 借鉴 VeighNa（vn.py）的 Gateway/模块化分层、freqtrade 的 dry-run 与防前视机制，见 [`docs/RESEARCH.md`](docs/RESEARCH.md)
- **零第三方依赖**：纯 Python 3.10+ 标准库，`python -S` 下也能运行
- 先有 [`docs/PRD.md`](docs/PRD.md) 定稿，再开发，最后用 [`scripts/run_acceptance.py`](scripts/run_acceptance.py) 逐条验收；P0 未达标即打回返工

> ⚠️ **本系统不连接任何交易账户，不读取 API Key，不调用任何下单接口。** 所谓「实盘测试」= 接入真实只读行情 + 本地模拟撮合，只输出信号与模拟持仓。
>
> ⚠️ 内置生成器产出的是**合成数据（synthetic）**，不是 BTC/ETH 真实历史行情，仅用于功能验证，禁止用于投资结论。真实行情请用自有 CSV 或公开只读行情端点。
>
> ⚠️ 撮合保真度为 `BAR_APPROX`：bar 级 next-open 近似，不等同逐笔/L2 队列级成交。15m 属日内中频，不是毫秒级 HFT。

---

## 快速开始

```bash
# 0) 环境：Python 3.10+，无需安装任何依赖
python --version

# 1) 用合成数据跑一次完整回测（默认 5000 根 15m bar × 2 标的）
python -m quantbt.cli backtest --config config/backtest.example.json

# 2) 查看可用策略
python -m quantbt.cli list-strategies

# 3) 生成标注为合成的示例 CSV，再用真实格式的数据跑回测
python -m quantbt.cli make-sample-data --out data/sample_15m.csv --bars 5000
python -m quantbt.cli backtest --config config/backtest.example.json \
    --data-path data/sample_15m.csv --strategy bb_rsi_reversion -o artifacts/csv_backtest

# 4) 实盘信号模拟（离线回放，零真实交易）
python -m quantbt.cli paper --config config/paper.example.json --replay

# 5) 接真实只读行情轮询（Ctrl+C 优雅退出；网络不可用时请改用 --replay）
python -m quantbt.cli paper --config config/paper.example.json --live --max-bars 200

# 6) 防前视 / 安全自检
python -m quantbt.cli validate --config config/backtest.example.json

# 7) 全量自动化测试
python -m unittest discover -s tests -v

# 8) PRD 逐条代码验收（P0 全绿才退出 0）
python scripts/run_acceptance.py
```

产物默认在 `artifacts/backtest/` 与 `artifacts/paper/`：

| 文件 | 内容 |
|---|---|
| `result.json` | 指标、信号、成交、交易、权益曲线、元信息、研究附录、盈亏分解 |
| `report.md` / `report.html` | 人读报告；HTML 含纯 SVG 权益/回撤曲线，无外部依赖 |
| `trades.csv` | 逐笔完整平仓交易 |
| `signals.jsonl` | 每条信号一行（UTC 时间、标的、方向、目标仓位、原因） |
| `positions.json` / `audit.log` | paper 模式的模拟持仓快照与安全审计日志 |

---

## Web 控制台（可视化查看 / 发起回测）

```bash
python scripts/web_console.py --port 8765
# 浏览器打开 http://127.0.0.1:8765/
```

零依赖的本地控制台：系统总览（指标卡片 + 纯 SVG 权益/回撤曲线）、**策略实验室**、发起新回测并切换历史运行、逐笔交易与信号流、PRD 验收逐条结果、数据源指引、项目文档全文。控制台只调用本项目 CLI，不连接任何交易账户。

**策略实验室**（左侧第二项）可直接调参回测，无需改代码：

- 切换 4 个策略，参数表单按 `param_schema` 自动生成；`factor_combo` 提供 6 个可勾选因子（`ema_trend` / `rsi_reversion` / `bollinger` / `momentum` / `donchian` / `adx_gate`），每个因子可单独改周期、阈值、权重系数，并选 `weighted` / `vote` / `any` 组合规则
- 10 个成本与仓位系数（手续费、滑点、初始资金、仓位上限、调仓阈值、`position_sizing`、成交价、做空开关）实时可调
- 「加入对比清单」攒多个方案后「运行全部对比」，结果表并排比较收益/夏普/回撤/交易数/手续费；参数网格结果按夏普排序
- CLI 等价参数见 [`docs/USAGE.md`](docs/USAGE.md) §11；**每个策略参数、因子参数、成本系数的定义、公式、默认值、取值范围与调参影响**见 [`docs/LAB_MANUAL.md`](docs/LAB_MANUAL.md)（由代码定义自动生成，实验室「📖 操作手册」按钮可直接打开，另有带目录的 `artifacts/lab_manual.html`）。改定义后运行 `python scripts/build_lab_manual.py` 重新生成，验收 F-23 会检查覆盖率

也可以生成一个**离线单文件快照**（数据内嵌，双击即可查看，无需起服务）：

```bash
python scripts/web_console.py --build-static    # -> artifacts/console.html
```

## 真实回测数据

默认示例用的是**合成数据**，只用于验证功能。真实 BTC/ETH 15m 数据请走交易所官方归档（可校验 SHA-256）：

```bash
python scripts/import_binance_archive.py --symbol BTCUSDT --interval 15m \
    --months 2025-01:2025-06 --out data/real/BTCUSDT_15m.csv
python scripts/import_binance_archive.py --symbol ETHUSDT --interval 15m \
    --months 2025-01:2025-06 --out data/real/ETHUSDT_15m.csv
# 合并为一份带 symbol 列的双标的 CSV（合并命令见 docs/DATA_SOURCES.md）
python -m quantbt.cli backtest --config config/backtest.example.json \
    --data-path data/real/BTC_ETH_15m_2025-01.csv --strategy ema_trend -o artifacts/real_bt
```

**已实测**：本地导入了 2025-01 的 BTC/ETH 官方 15m 归档，两个 zip 的 SHA-256 均通过，共 5952 根 bar、0 拒绝行、0 缺口；`artifacts/real_bt/` 是真实数据回测产物（`data_is_synthetic=false`）。注意官方归档 2025 年起时间戳为**微秒**，导入脚本已自动归一化为毫秒。

数据源可靠性分级、CSV 契约、八条质量红线、上线自检清单见 [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md)。

---

## 核心设计

| 机制 | 实现 |
|---|---|
| 防前视 | `Bar.emit_ts = close_time`；`BarView` **物理裁剪**可见数据；信号在 N 收盘产生、**N+1 开盘成交**；预热期不下单；末根 bar 信号丢弃；`validate` 截断重放一致性检测 |
| 撮合/成本 | `BarFillHandler`：next-open 参考价、bps 滑点并钳制在该 bar 的 high/low 内、taker 双边手续费、资金不足/最小名义额拒单 |
| 组合 | 逐 bar mark-to-market，恒等式 `equity = cash + Σ(pos × close)` 每根 bar 成立 |
| 指标 | 增量式 EMA/SMA/RSI/ATR/Bollinger/ROC/ADX，O(n) 且结构上无法读到未来 |
| 策略 | `ema_trend`（趋势）、`bb_rsi_reversion`（均值回归）、`atr_breakout`（波动突破）、`factor_combo`（6 个可插拔因子 + 权重/规则可调）；参数化 + 声明 `warmup_bars` |
| 一致性 | 回测与 paper **共用同一个 `CoreLoop`、同一个 `ExecutionHandler`、同一个 `CostModel`**，信号序列逐条一致 |
| 安全锁 | ① 全仓 AST 静态扫描（禁止下单调用/交易 SDK/密钥读取/非 GET 请求）② 网络白名单仅公开行情域名且仅 GET ③ 运行时 `SafetyGuard` 断言 + 启动横幅 + 审计日志 |

### 研究工具

```bash
# Walk-forward 样本外（purge + embargo）
python -m quantbt.cli backtest --config config/backtest.example.json --walk-forward

# 成本压力测试 0.5x / 1x / 2x / 4x
python -m quantbt.cli backtest --config config/backtest.example.json --cost-stress

# 参数网格（按样本内夏普排序，报告标注过拟合风险）
python -m quantbt.cli backtest --config config/backtest.example.json \
    --grid '{"fast":[8,16],"slow":[48]}' --run-grid

# 多策略组合（加权/投票 + 子策略权益相关性）
python -m quantbt.cli backtest --config config/backtest.example.json \
    --portfolio ema_trend,atr_breakout --portfolio-rule mean
```

---

## 验收与返工

`docs/PRD.md` 是唯一验收基准：初版定义 F-01~F-15 P0、N-01~N-08 非功能需求与 P1 功能；v1.1 增量追加 F-21 / F-22 / F-23 三条 P0（可调参数与因子、缺陷修复、策略实验室）。

```bash
python scripts/run_acceptance.py
```

- 每条判定都执行**真实命令或真实断言**并输出证据，禁止跳过或硬编码 PASS
- 任一 P0 FAIL → 退出码 1，生成 `artifacts/rework_list.md`，`docs/ACCEPTANCE.md` 标记「整项目打回返工」
- 修复后必须**全量重跑**，每轮结果写入 `docs/ACCEPTANCE.md` 历史章节，返工次数如实记录
- 传送门：[验收报告](docs/ACCEPTANCE.md) · [使用说明](docs/USAGE.md) · [数据源指引](docs/DATA_SOURCES.md) · [调研笔记](docs/RESEARCH.md)

当前状态（最新一轮，详见 `docs/ACCEPTANCE.md`）：**28 项检查 / 22/22 P0 PASS，验收通过**；**208 个自动化用例全部通过**。P1 信息项中 F-18 / F-20 亦已 PASS；P1 功能清单仅剩 F-19（可选 WebSocket 实时流）为遗留项，已在验收报告明确列出。

---

## 目录

```
config/     示例配置（backtest / paper）
quantbt/    core(模型/配置/工具) · data(三数据源/校验) · strategy · engine · 指标/绩效/报告/CLI
tests/      unittest 用例（数据、撮合、指标、防前视、安全、paper 一致性、CLI、验收机制…）
scripts/    run_acceptance.py（PRD 逐条验收）· web_console.py（控制台 / 离线快照）· import_binance_archive.py（官方归档导入）
docs/       RESEARCH.md · PRD.md · ACCEPTANCE.md · USAGE.md · DATA_SOURCES.md · LAB_MANUAL.md（操作手册）
artifacts/  运行产物（报告、日志、验收历史）
data/       用户 CSV / 生成的合成示例数据
```

---

> **免责声明**：以上内容基于公开数据和量化分析，仅供参考，不构成投资建议。市场有风险，投资需谨慎。任何投资决策应结合个人风险承受能力、资金状况和投资目标独立判断，必要时咨询持牌专业机构。过往表现不预示未来收益。
