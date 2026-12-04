# 回测数据从哪里拿：可靠性分级与落地指引

> 结论先行：**BTC/ETH 15m 回测，首选交易所官方历史归档 `data.binance.vision`**（免费、无 Key、逐月文件、附带 `.CHECKSUM` SHA-256，可校验、可复现）。用它打底，再用公开 REST 分页补齐最近几个月。**不要用 Kaggle 二手包、聚合价或合成数据下任何投资结论。**

---

## 一、可靠性分级

| 级别 | 来源 | 覆盖 | 校验能力 | 适用场景 | 结论 |
|---|---|---|---|---|---|
| **A（推荐）** | Binance 官方归档 `data.binance.vision` → `data/spot/monthly/klines/<SYMBOL>/15m/` | BTCUSDT / ETHUSDT 自 2017-08 起，15m 逐月 zip | 每个 zip 有 `.CHECKSUM`（SHA-256），可离线验真 | 主力回测数据集 | ✅ 首选 |
| **A-** | Binance 公开 REST K 线（`/api/v3/klines`，1000 根/次，`startTime` 分页） | 最近全量，可追到当日 | 与归档逐 bar 比对 | 增量更新、paper 实时行情 | ✅ 补最新 + 实盘同源 |
| **B** | Coinbase Exchange candles（granularity=900）、Kraken OHLC（interval=15） | 较长，但单次 300/720 根 | 无发布方校验和 | 跨所交叉验证、稳健性检验 | ⭕ 辅助 |
| **B-** | OKX / Bybit / Bitfinex 官方 K 线（可借 ccxt 之类工具离线抓取） | 视交易所而定 | 视交易所而定 | 多交易所一致性 | ⭕ 辅助（注意本仓库零依赖、且安全策略禁止在运行时引入交易 SDK） |
| **C（专业级，付费）** | Tardis.dev、Kaiko、CoinAPI、Amberdata | 逐笔成交 + L2 订单簿 + 历史快照 | 有 | 真高频、队列/滑点建模、盘口策略 | 💰 需要 tick/L2 时才买 |
| **D（不建议）** | Kaggle 二手数据集、yfinance / Yahoo、CoinGecko、各类"免费 CSV 下载站" | 不齐 | 无 | 粗略想法验证 | ❌ 聚合价、复权口径、缺口、来源不明 |

**为什么 A 级是"可靠"**：一手交易所原始 K 线、时间戳为 UTC 毫秒、15m 网格固定、文件级哈希可验证、任何人可复现同一份数据。D 级的问题不是"精度低"，而是**你无法证明它没被改过、没缺 bar、没混过其他交易所的价**——这会让回测结论不可信且不可复现。

> 社区实测统计（Strategy Arena 对 Binance 月度归档逐文件核对 CHECKSUM，截至 2026-10）：BTCUSDT 15m 约 32 万根、111 个月度文件、约 7 MB，官方归档本身存在约 32 处缺口（维护/宕机），**缺口应如实保留，而不是插值填充**。

---

## 二、本系统的接入方式（已实现）

### 1) 官方归档 → 系统 CSV（推荐）

```bash
# 先看会下载哪些文件（不联网）
python scripts/import_binance_archive.py --symbol BTCUSDT --interval 15m \
    --months 2025-01:2025-06 --dry-run

# 实下载（逐月校验 SHA-256，拒绝 OHLC 异常行 / 未收盘 bar，输出缺口统计与 manifest）
python scripts/import_binance_archive.py --symbol BTCUSDT --interval 15m \
    --months 2025-01:2025-06 --out data/real/BTCUSDT_15m.csv
python scripts/import_binance_archive.py --symbol ETHUSDT --interval 15m \
    --months 2025-01:2025-06 --out data/real/ETHUSDT_15m.csv

# 用真实数据回测
python -m quantbt.cli backtest --config config/backtest.example.json \
    --data-path data/real/BTCUSDT_15m.csv --strategy ema_trend -o artifacts/real_bt
```

脚本会同时写 `*.manifest.json`：记录每个月 zip 的 SHA-256、行数、拒绝行数、估算缺口数、首末时间戳。**把这份 manifest 和回测报告一起归档**，别人才能复现你的结果。

> 多标的：当前 CLI 一次接一个 CSV 文件，先分别导入两个标的，再合并成一份含 `symbol` 列的 CSV（本脚本输出的每行已带 `symbol`，直接拼接、按 `open_time` 排序即可）。

### 2) 公开 REST 增量 / 实盘同源

`quantbt/data/binance.py` 内的 `BinancePublicFeed` 只读、白名单主机、GET only，分页拉取并丢弃未收盘 bar；`paper --live` 用它接真实行情。归档打底 + REST 补最新，能保证**回测与 paper 用的是同一个交易所、同一个交易对、同一个口径**。

### 3) 系统要求的 CSV 契约

| 列 | 必填 | 说明 |
|---|---|---|
| `symbol` | 建议 | `BTC/USDT`；有此列时按标的过滤 |
| `open_time` | ✅ | epoch ms / s 或 ISO-8601（UTC），必须是 15m 网格起点 |
| `close_time` | 可选 | 缺省 = `open_time + interval - 1` |
| `open` `high` `low` `close` `volume` | ✅ | 数值，须满足 `high ≥ max(o,c)`、`low ≤ min(o,c)` |
| `is_closed` | 可选 | `1` = 已收盘；未收盘 bar 会被直接跳过 |
| `synthetic` | 可选 | **真实数据务必留空或写 `0`**；写 `1` 会被永久标记为合成数据 |

`CSVFeed` 载入后强制调用 `validate_bars`：拒绝缺列、乱序、重复时间戳、OHLC 矛盾、周期不对齐。

### 4) 本次已实测跑通（2026-11-29）

不是纸面建议，以下链路已在本地真实执行：

```bash
# 两个标的各拉一个月（各自校验 SHA-256）
python scripts/import_binance_archive.py --symbol BTCUSDT --interval 15m --months 2025-01 --out data/real/BTCUSDT_15m.csv
python scripts/import_binance_archive.py --symbol ETHUSDT --interval 15m --months 2025-01 --out data/real/ETHUSDT_15m.csv

# 合并为一份带 symbol 列的双标的 CSV（默认配置可直接使用）
python -c "import csv; from pathlib import Path; \
rows=[]; [rows.extend(list(csv.reader(open(p,encoding='utf-8')))[1:]) for p in ['data/real/BTCUSDT_15m.csv','data/real/ETHUSDT_15m.csv']]; \
rows.sort(key=lambda r:(int(r[1]),r[0])); \
w=csv.writer(open('data/real/BTC_ETH_15m_2025-01.csv','w',encoding='utf-8',newline='')); \
w.writerow(['symbol','open_time','close_time','open','high','low','close','volume','is_closed','synthetic','source']); w.writerows(rows)"

# 真实数据回测
python -m quantbt.cli backtest --config config/backtest.example.json \
    --data-path data/real/BTC_ETH_15m_2025-01.csv --strategy ema_trend -o artifacts/real_bt
```

实测结果：

| 项 | 结果 |
|---|---|
| 归档校验 | 两个 zip 的 `.CHECKSUM` SHA-256 均通过 |
| 行数 | BTC 2976 + ETH 2976 = 5952 根 15m bar，`rejected_rows=0`，`missing_bars_estimated=0` |
| 时间戳 | `timestamp_units_detected = ["us"]`，已归一化为毫秒 |
| 区间 | 2025-01-01 00:00 UTC ~ 2025-01-31 23:45 UTC |
| 回测 | `bars=5952, signals=5952, fills=54, trades=27`；总收益 **-14.55%**、最大回撤 17.88%、胜率 22.2% |
| 元信息 | `data_is_synthetic = false`，`provenance` 记录标的/行数/首末时间/来源文件 |

> 这个 -14.55% 只说明 `ema_trend` 在 2025 年 1 月这段真实行情上表现不好，**不是投资结论**，也不代表策略在其他区间的表现。要判断策略是否有效，请用多年数据 + walk-forward 样本外 + 成本压力测试。它的意义是：系统已能吃到可校验、可复现的真实行情，且与合成数据结果明显不同（合成示例为 -37.15%）。

---

## 三、"可靠"不只是"能下载"：八条质量红线

1. **时区与网格**：统一 UTC，15m 对齐到 `:00/:15/:30/:45`，`open_time` 用毫秒。时区错一格 = 系统性前视偏差。
2. **时间戳单位必须归一化**（实测踩坑）：官方归档**早期用毫秒（13 位），2025 年起改用微秒（16 位）**，例如 `BTCUSDT-15m-2025-01.zip` 首行是 `1735689600000000`。把它当毫秒喂进流水线，`close_time` 会远大于当前时间，于是**每一根 bar 都被当作"未收盘"静默丢弃**——下载 2976 行却输出 0 行，而且不报错。`scripts/import_binance_archive.py` 的 `to_millis()` 统一处理 秒 / 毫秒 / 微秒 / 纳秒，并在 manifest 里记录 `timestamp_units_detected`。
3. **只吃收盘 bar**：正在形成的最后一根 K 线必须丢弃（系统在数据层与引擎层各拦一次）。
4. **缺口如实记录**：交易所维护/宕机会产生真空档。**不要用前值填充价格造 bar**，那会凭空造出不存在的成交机会；记为缺口并在报告披露。
5. **哈希与血缘**：归档 `.CHECKSUM` 必验；报告里带 `config_hash`、`provenance`、数据文件哈希，结果才可复现。
6. **标的口径一致**：`BTCUSDT` 现货 ≠ `BTCUSDT` 永续合约 ≠ `BTCUSD`。选一个，全程不换；回测和实盘必须同源，否则资金费率、价差、深度全对不上。
7. **警惕幸存者偏差**：只用"今天还活着"的交易对做全市场回测会高估收益；BTC/ETH 无此问题，扩标的时要注意。
8. **明确数据保真度边界**：K 线（OHLCV）只能支撑 `BAR_APPROX` 级撮合——本系统用 next-open 成交 + 滑点钳制在当根 high/low 内。**15m 属日内中频，不是毫秒级 HFT**；若要研究排队、盘口冲击、逐笔滑点，必须上 C 级 tick/L2 数据并换撮合模型。

---

## 四、上线前的自检清单

- [ ] 数据源是 A 级（官方归档 + CHECKSUM 校验通过）
- [ ] `manifest.json` 里的 `missing_bars_estimated` 已查看并接受
- [ ] `result.json` 里 `data_is_synthetic == false`、`data_source` 指向真实 CSV
- [ ] 报告中 `start_utc ~ end_utc` 与预期区间一致，bar 数 = 预期 15m 根数
- [ ] `python -m quantbt.cli validate` 防前视自检通过
- [ ] 同一份数据跑 `walk-forward` 样本外，而不是只看全样本最优参数
- [ ] 成本压力测试（0.5x~4x 手续费/滑点）后策略仍不崩

---

*免责声明：以上内容基于公开数据和量化分析，仅供参考，不构成投资建议。市场有风险，投资需谨慎。*
