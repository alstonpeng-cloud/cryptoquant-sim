# 策略实验室操作手册

> **CryptoQuant Sim v1.1 · 基准 `docs/PRD.md` v1.1**。本手册由 `scripts/build_lab_manual.py` 从 `quantbt/param_docs.py`、策略注册表、因子目录与 `DEFAULT_CONFIG` **自动生成**，请勿手工编辑；改定义请改源码后重新运行生成命令。

覆盖：4 个策略的全部 24 个参数、6 个因子的全部 14 个参数、3 种组合规则、10 个成本/仓位系数、9 个通用运行项，以及操作流程、配方与排错。

```bash
python scripts/web_console.py --port 8765   # 打开控制台 → 左侧「策略实验室」
python scripts/build_lab_manual.py          # 重新生成本手册
```

## 1. 六步操作流程

| 步骤 | 操作说明 |
|---|---|
| ① 选策略 | 左侧「策略实验室」顶部下拉选择策略；切换会重置参数为该策略默认值。每个输入框下方的灰色小字就是该参数的定义。 |
| ② 勾因子 | 仅 factor_combo 显示因子库。勾选后点卡片标题展开，可改该因子的周期/阈值与权重系数；卡片内会显示公式与参数说明。 |
| ③ 设系数 | 「成本 / 仓位系数」区调手续费、滑点、调仓阈值、资金分配等；「数据 / 区间」区选数据与标的。 |
| ④ 运行 | 点「运行当前方案」立即跑一次；或先「加入对比清单」攒多个方案，再「运行全部对比」。日志区可核对实际执行的 CLI 命令。 |
| ⑤ 读结果 | 对比表并排显示总收益 / 夏普 / 最大回撤 / 交易数 / 手续费；点运行 ID 可跳到总览看权益曲线与逐笔成交。 |
| ⑥ 查手册 | 点「📖 操作手册」随时查看每个因子、策略、系数的完整定义；控制台「文档」页也有 LAB_MANUAL.md 全文。 |

界面分区：① 策略 / 因子 / 系数　② 成本 / 仓位系数　③ 数据 / 区间 / 研究选项　④ 运行与方案对比　⑤ 对比结果与参数网格　⑥ 运行日志（可核对实际 CLI 命令）。

## 2. 通用运行项（9 项）

| 界面字段 | 定义 | 默认值 / 取值 | CLI 等价 |
|---|---|---|---|
| 策略 | 选择 4 个策略之一；切换后表单按 param_schema 自动重建并载入该策略默认值。 | factor_combo（控制台默认） | --strategy |
| 标的（逗号分隔） | 回测标的列表，必须与所选 CSV 的 symbol 列取值完全一致。 | BTC/USDT,ETH/USDT | --symbols BTC/USDT,ETH/USDT |
| 周期 | K 线周期，用于合成数据生成与时间网格校验；真实 CSV 的 bar 必须与该周期对齐（UTC、15m 对齐到 :00/:15/:30/:45）。 | 15m，可选 1m/3m/5m/15m/30m/1h/2h/4h/6h/8h/12h/1d | --interval 15m |
| 数据 CSV | 项目内 CSV 路径；留空则使用内置合成数据（报告中标注 synthetic，禁止用于投资结论）。路径必须存在且位于项目目录内。 | data/real/BTC_ETH_15m_2025-01.csv（2025-01 官方归档，5952 行） | --data-path |
| 合成数据 bar 数 | 合成数据每标的生成的 bar 数，仅在留空数据 CSV 时生效；服务端会钳制到 [100, 50000]。 | 2000 | --bars 2000 |
| 方案名称 | 对比结果表里的标签，只影响展示，不进入回测配置哈希。 | 策略名 + 当前时间 | （无） |
| Walk-forward | 滚动训练/样本外切分（含 purge 与 embargo），结果写入 research.walkforward，用于检验参数是否过拟合。 | 关闭 | --walk-forward |
| 成本压力 | 把手续费与滑点按 0.5x / 1x / 2x / 4x 同时缩放重跑，结果写入 research.cost_stress，检验策略对交易成本的敏感度。 | 关闭 | --cost-stress |
| 参数网格 JSON | 形如 {"entry_threshold":[0.1,0.3]} 的组合字典，每个组合单独跑一次并单独计算 config_hash；结果表按夏普降序展示。 | 空 | --grid '{"weight":[0.5,0.9]}' --run-grid |

## 3. 四个策略（逐参数定义）

### 3.1 `atr_breakout` — Donchian 突破 + ATR 止损

收盘突破前 N 根高点入场，跌破前 M 根低点或 ATR 跟踪止损离场。只做多。

| 项目 | 内容 |
|---|---|
| 入场条件 | close > prior_high（前 entry_window 根最高价，不含当前 bar）→ LONG，同时设 stop = close - atr_stop_mult × ATR。 |
| 离场条件 | close < prior_low（前 exit_window 根最低价）或 close < stop → FLAT。 |
| 持仓方向 | 只做多（LONG / FLAT） |
| 预热长度 | max(entry_window, exit_window, atr_period) + 5（默认参数下 = 29 根 bar，预热期只发 FLAT） |
| 取值约束 | 三个窗口均为 int >= 2；atr_stop_mult > 0；weight ∈ (0,1] |

**参数**

| 参数 | 定义（界面灰色小字同此） | 默认值 | 类型 |
|---|---|---|---|
| entry_window | 入场通道回看窗口（int >= 2），默认 24。调大 → 突破更难、信号更少但更强。 | 24 | int |
| exit_window | 离场通道回看窗口（int >= 2），默认 12。调小 → 止损/离场更贴近近期低点、更灵敏。 | 12 | int |
| atr_period | ATR（真实波幅）周期（int >= 2），默认 14。 | 14 | int |
| atr_stop_mult | 止损距离 = atr_stop_mult × ATR（>0），默认 2.5。调大 → 止损更宽、单笔亏损可能更大但不易被震出。 | 2.5 | float |
| weight | 信号目标仓位权重 (0,1]，默认 0.95。 | 0.95 | float |

### 3.2 `bb_rsi_reversion` — 布林带 + RSI 均值回归

价格触及布林下轨且 RSI 超卖时买入，回到中轨或 RSI 修复时离场。只做多。

| 项目 | 内容 |
|---|---|
| 入场条件 | close <= mean - k*std 且 RSI < rsi_oversold → 发出 LONG。 |
| 离场条件 | 持仓中 close >= mean（中轨）或 RSI >= rsi_exit → 发出 FLAT。 |
| 持仓方向 | 只做多（LONG / FLAT） |
| 预热长度 | max(period, rsi_period) + 10（默认参数下 = 30 根 bar，预热期只发 FLAT） |
| 取值约束 | period/rsi_period 为 int >= 2；k > 0；0 <= rsi_oversold < rsi_exit <= 100；weight ∈ (0,1] |

**参数**

| 参数 | 定义（界面灰色小字同此） | 默认值 | 类型 |
|---|---|---|---|
| period | 布林带滚动窗口（int >= 2），默认 20。 | 20 | int |
| k | 带宽倍数（>0），默认 2.0。调大 → 下轨更低、入场条件更苛刻、交易更少。 | 2.0 | float |
| rsi_period | RSI 周期（int >= 2），默认 14。 | 14 | int |
| rsi_oversold | 超卖阈值，需满足 0 <= rsi_oversold < rsi_exit <= 100，默认 32。调高 → 更容易触发买入。 | 32.0 | float |
| rsi_exit | RSI 离场阈值，默认 55。调低 → 更早止盈、持仓更短。 | 55.0 | float |
| weight | 信号目标仓位权重 (0,1]，默认 0.90。 | 0.9 | float |

### 3.3 `ema_trend` — EMA 金叉趋势

经典的快慢均线金叉/死叉系统，可选 ADX 震荡过滤。只做多。

| 项目 | 内容 |
|---|---|
| 入场条件 | 上一根 diff<=0 且当前 diff>0（金叉），并且 use_adx_filter=False 或 ADX>=adx_min → 发出 LONG。 |
| 离场条件 | 上一根 diff>=0 且当前 diff<0（死叉）→ 发出 FLAT；持仓期间每根 bar 持续发 LONG。 |
| 持仓方向 | 只做多（LONG / FLAT） |
| 预热长度 | slow + 20（默认参数下 = 68 根 bar，预热期只发 FLAT） |
| 取值约束 | 1 <= fast < slow（均为 int）；adx_min >= 0；weight ∈ (0,1] |

**参数**

| 参数 | 定义（界面灰色小字同此） | 默认值 | 类型 |
|---|---|---|---|
| fast | 快线 EMA 周期（int），必须满足 1 <= fast < slow。默认 12。 | 12 | int |
| slow | 慢线 EMA 周期（int），决定趋势尺度与预热长度。默认 48。 | 48 | int |
| use_adx_filter | 是否启用 ADX 趋势强度过滤。True 时只有 ADX>=adx_min 的金叉才开仓，可避开震荡市假突破。默认 True。 | true | bool |
| adx_min | ADX 门槛（>=0）。调高 → 只在强趋势开仓、交易更少；调低 → 更敏感、假信号更多。默认 20。注意 ADX 周期在实现中固定为 14，不可调。 | 20.0 | float |
| weight | 信号目标仓位权重 (0,1]，默认 0.95。之后还会被 max_position_weight 截断、被 equal_weight 按标的数均分。 | 0.95 | float |

### 3.4 `factor_combo` — 可插拔因子组合

把任意勾选的因子各自打成 [-1,+1] 的分数，按组合规则合成一个综合分数，再用开/平仓阈值转成目标仓位。唯一可发 SHORT 信号的策略。

| 项目 | 内容 |
|---|---|
| 入场条件 | 空仓时综合分数 >= entry_threshold → LONG；若 allow_short_signals=True 且分数 <= -entry_threshold → SHORT。 |
| 离场条件 | 多头时分数 <= exit_threshold → FLAT；空头时分数 >= -exit_threshold → FLAT；否则维持原方向。 |
| 持仓方向 | 默认只做多；allow_short_signals 与 cost.allow_short 同时为真时可做空 |
| 预热长度 | max(所有已选因子 warmup) + 5（默认参数下 = 55 根 bar，预热期只发 FLAT） |
| 取值约束 | 0 <= exit_threshold <= entry_threshold <= 1 且 entry_threshold > 0；weight ∈ (0,1]；factors 非空且不重复 |

**参数**

| 参数 | 定义（界面灰色小字同此） | 默认值 | 类型 |
|---|---|---|---|
| factors | 启用的因子名列表，非空、不可重复。至少保留一个方向型因子，只勾 adx_gate 不会开仓。 | ["ema_trend", "rsi_reversion", "momentum"] | factor_list |
| factor_params | 按因子名索引的参数覆盖表，例如 {"bollinger":{"k":1.5}}；未写的字段用该因子默认值。填写未知因子或未知字段都会报错。 | {} | factor_params |
| weights | 按因子名索引的权重系数，仅 weighted 规则生效，未写视为 1.0。允许负数（可反转因子方向），分母用权重绝对值之和。 | {} | weights |
| rule | 组合规则：weighted（加权平均）/ vote（多空票数差）/ any（取绝对值最大的分数）。详见手册「组合规则」。 | "weighted" | enum |
| entry_threshold | 开仓阈值 (0,1]，需 >= exit_threshold。调高 → 只在强信号开仓、交易更少；调低 → 更频繁。默认 0.20。 | 0.2 | float |
| exit_threshold | 平仓阈值 [0, entry_threshold]，默认 0.0（分数转负即离场）。调高会提前离场；它与 entry_threshold 之间形成滞回区间，可抑制反复开平。 | 0.0 | float |
| weight | 信号目标仓位权重 (0,1]，默认 0.90。 | 0.9 | float |
| allow_short_signals | 允许负分触发 SHORT 信号。⚠ 这是策略层开关，还需 cost.allow_short=True 才会真正成交，否则 SHORT 会被降级为 FLAT。默认 False。 | false | bool |

默认因子集：`["ema_trend", "rsi_reversion", "momentum"]`；切换策略会重置为该策略默认值，手填 `--params` 时注意因子名不可重复。

## 4. 六个因子（逐参数定义）

每个因子输出一个 `[-1, +1]` 的分数：`+1` 最强看多、`-1` 最强看空、`0` 中性。所有指标增量式计算，只读已经收盘的 bar。

### 4.1 `ema_trend` — EMA 趋势（趋势跟随）

快慢两条指数均线之差，按收盘价的一定百分比归一化，得到趋势方向与强度的连续分数。正分看多、负分看空。

```text
score = clamp((EMA_fast - EMA_slow) / (close * scale_pct / 100), -1, +1)
```

| 项目 | 内容 |
|---|---|
| 分数范围 | [-1, +1]，0 表示两条均线重合 |
| 预热长度 | slow + 2 |
| 默认参数 | {"fast": 12, "slow": 48, "scale_pct": 0.5} |
| 是否方向因子 | 是 |
| 注意事项 | 参数校验要求 fast < slow 且所有数值 > 0；在窄幅震荡里会频繁穿零，适合与 adx_gate 搭配。 |

**参数**

| 参数 | 定义 | 默认值 |
|---|---|---|
| fast | 快线 EMA 周期（单位：bar）。越小越灵敏、噪声越多；必须小于 slow。默认 12。 | 12 |
| slow | 慢线 EMA 周期，决定趋势观察尺度，同时决定该因子的预热长度 slow+2。默认 48。 | 48 |
| scale_pct | 归一化分母占收盘价的百分比。价差达到 close×scale_pct% 时分数饱和到 ±1；调小会让分数更容易打满、更激进。默认 0.5（0.5% 价差即满分）。 | 0.5 |

### 4.2 `rsi_reversion` — RSI 均值回归（均值回归）

RSI 相对 50 中轴的反向偏离：超卖给正分（买），超卖给负分。属于逆势因子。

```text
score = clamp((50 - RSI) / (50 - oversold), -1, +1)；RSI = oversold 时恰为 +1
```

| 项目 | 内容 |
|---|---|
| 分数范围 | [-1, +1]，+1 超卖、-1 超买 |
| 预热长度 | period + 3 |
| 默认参数 | {"period": 14, "oversold": 32.0, "overbought": 68.0} |
| 是否方向因子 | 是 |
| 注意事项 | overbought 目前是校验用参数，不是打分参数；想让超买侧更敏感请调 oversold 或权重。 |

**参数**

| 参数 | 定义 | 默认值 |
|---|---|---|
| period | RSI 计算周期（单位：bar），默认 14；预热长度 period+3。 | 14 |
| oversold | 超卖阈值，取值 (0,50)。同时是归一化基准：RSI 跌到该值时分数达到 +1。默认 32。 | 32.0 |
| overbought | 超买阈值，取值 (50,100)。⚠ 当前实现只用它校验 0<oversold<50<overbought<100，不参与分数计算；单独调它不会改变回测结果。默认 68。 | 68.0 |

### 4.3 `bollinger` — 布林带位置（均值回归）

收盘价在滚动窗口中的 z-score 取负号：价格越偏离均值，反向押注越强。

```text
z = (close - mean) / std;  score = clamp(-z / k, -1, +1)；std≈0 时记 0
```

| 项目 | 内容 |
|---|---|
| 分数范围 | [-1, +1]，跌破下轨为正、突破上轨为负 |
| 预热长度 | period + 2 |
| 默认参数 | {"period": 20, "k": 2.0} |
| 是否方向因子 | 是 |
| 注意事项 | 窗口是等权滚动窗口而非 EMA；波动率骤降时 std≈0，该因子会退化为 0 分。 |

**参数**

| 参数 | 定义 | 默认值 |
|---|---|---|
| period | 滚动均值/标准差的窗口长度（单位：bar），默认 20；预热长度 period+2。 | 20 |
| k | 标准差倍数，也是分数的缩放除数。k 越大分数越温和、越不易饱和；k=2 时 ±2σ 对应 ∓1。默认 2.0。 | 2.0 |

### 4.4 `momentum` — ROC 动量（趋势跟随）

过去 period 根 bar 的累计涨跌幅（ROC），正分代表上涨动能。

```text
roc = (close / close[-period] - 1) * 100 (%);  score = clamp(roc / scale_pct, -1, +1)
```

| 项目 | 内容 |
|---|---|
| 分数范围 | [-1, +1]，涨幅达到 scale_pct% 时饱和为 +1 |
| 预热长度 | period + 2 |
| 默认参数 | {"period": 20, "scale_pct": 2.0} |
| 是否方向因子 | 是 |
| 注意事项 | 与 ema_trend 同属趋势族，同时启用会高度相关，建议用 weights 降低其中一个的话语权。 |

**参数**

| 参数 | 定义 | 默认值 |
|---|---|---|
| period | 回看 bar 数，内部保留 period+1 个收盘价，默认 20；越大越偏中长周期。 | 20 |
| scale_pct | 涨跌幅归一化尺度（百分点）。roc 等于该值时分数为 +1；调小更敏感。默认 2.0（2% 涨幅即满分）。 | 2.0 |

### 4.5 `donchian` — Donchian 通道突破（突破）

用「上一根 bar 之前」的窗口高低点判断突破：突破前高给 +1、跌破前低给 -1，通道内部按所处位置线性给分。

```text
close>prior_high → +1；close<prior_low → -1；否则 clamp((close-mid)/(span/2), -1, +1)，mid=(high+low)/2、span=high-low
```

| 项目 | 内容 |
|---|---|
| 分数范围 | [-1, +1]（大量 bar 会取到 ±1 的边界值） |
| 预热长度 | period + 2 |
| 默认参数 | {"period": 24} |
| 是否方向因子 | 是 |
| 注意事项 | 代码刻意先读 prior window 再 update 当前 bar，若把当前 bar 计入窗口会造成「突破恒成立」的前视偏差。窗口必须先填满，首次有效分数会更晚。 |

**参数**

| 参数 | 定义 | 默认值 |
|---|---|---|
| period | 通道回看窗口（单位：bar），默认 24；预热长度 period+2。 | 24 |

### 4.6 `adx_gate` — ADX 趋势强度门控（门控（非方向））

不产生方向，只输出一个 0~1 的 gate 乘数：ADX 低于门槛判定为震荡，把组合后的综合分数整体降权。

```text
gate = 1（ADX 未就绪或 ADX >= adx_min）否则 weak_multiplier；score 恒为 0；最终 composite = clamp(raw_score × Π gate, -1, +1)
```

| 项目 | 内容 |
|---|---|
| 分数范围 | score 恒为 0；gate ∈ (0, 1] |
| 预热长度 | period × 2 + 2 |
| 默认参数 | {"period": 14, "adx_min": 20.0, "weak_multiplier": 0.25} |
| 是否方向因子 | 否（门控，只降权） |
| 注意事项 | 它是乘性门控，不参与 weighted 的分子、也不参与 vote 的票数；只勾它一个因子时不会开仓（没有方向分数）。多个门控会连乘。 |

**参数**

| 参数 | 定义 | 默认值 |
|---|---|---|
| period | ADX 计算周期，默认 14；预热长度 period×2+2。 | 14 |
| adx_min | 趋势强度门槛。ADX ≥ 该值不降权，低于该值视为震荡市。默认 20。 | 20.0 |
| weak_multiplier | 弱趋势时的降权系数，取值 (0,1]。默认 0.25，即震荡市把综合分数打 2.5 折，从而更难越过开仓阈值。 | 0.25 |

## 5. 组合规则与分数合成

综合分 = 规则合成结果 × 所有门控因子的 `gate` 连乘，最后 clamp 到 `[-1,+1]`；与 `entry_threshold` / `exit_threshold` 比较的是这个最终值。

| 规则 | 公式 | 含义 | 适用场景 |
|---|---|---|---|
| weighted | score = Σ(w_i × s_i) / Σ\|w_i\| | 每个因子按权重系数贡献分数；权重越大话语权越大。分母取权重绝对值之和，因此权重整体放大不会改变结果，只有相对比例有意义。 | 想精细控制因子话语权、做因子权重研究时用。负权重可反转某因子方向。 |
| vote | score = (正分数个数 - 负分数个数) / 参与打分的因子数 | 只看符号不看强度；分数恰为 0 的因子不投票但仍计入分母。权重系数在 vote 下完全不生效。 | 因子量纲/尺度不统一，或想避免单个极端因子主导时用。 |
| any | score = argmax(\|s_i\|) 对应的 s_i | 取绝对值最大的那个因子的分数，其余因子（除门控外）被忽略；权重系数同样不生效。 | 想让「任一因子发出强信号」即可开仓时用，配合较高 entry_threshold 可过滤噪声。 |

**从分数到成交的完整链路**（任何一步都可能让信号不产生订单）：

```text
因子分数 [-1,+1] → 组合规则 → × gate → clamp → 与 entry/exit_threshold 比较 → Signal(target_weight)
  → min(target_weight, max_position_weight) → equal_weight 时 ÷ 标的数 → 目标名义额
  → |目标-当前| < max(min_notional, equity×rebalance_threshold_bps/10000) 则丢弃
  → Order → 下一根 bar 撮合（next_open / close 参考价 + bps 滑点 + 双边手续费）→ Fill → Trade
```

## 6. 成本 / 仓位系数（10 项逐条定义）

### 6.1 `fee_taker_bps`

Taker 手续费率，单位基点（1 bps = 0.01%）。买入与卖出双边各收一次。

| 项目 | 内容 |
|---|---|
| 计算 / 生效公式 | fee = 成交名义额 × fee_taker_bps / 10000；买入扣 notional+fee，卖出收 notional-fee |
| 调整后的影响 | 调高 → 总手续费上升、高频/高换手策略收益下降最明显。 |
| 取值范围与默认 | >= 0，控制台 0~200，默认 10（0.10%）（当前默认 `10.0`） |
| CLI 等价 | --fee-bps |
| 注意 | — |

### 6.2 `fee_maker_bps`

Maker 手续费率（bps）。⚠ 当前撮合模型 BarFillHandler 只按 taker 费率计费，这是预留字段。

| 项目 | 内容 |
|---|---|
| 计算 / 生效公式 | （当前未参与成交计算） |
| 调整后的影响 | 现阶段改动不会影响回测结果，请勿用它做成本敏感性分析。 |
| 取值范围与默认 | >= 0，默认 10（当前默认 `10.0`） |
| CLI 等价 | --maker-bps |
| 注意 | 预留字段；成本压力测试 cost_stress 只缩放 fee_taker_bps / fee_maker_bps / slippage_bps 三者，实盘撮合仍只计 taker。 |

### 6.3 `slippage_bps`

滑点，单位基点。买单上抬、卖单下压参考价，随后把成交价钳制在该 bar 的 high/low 之内。

| 项目 | 内容 |
|---|---|
| 计算 / 生效公式 | raw = ref × (1 ± slippage_bps/10000)；price = clamp(raw, bar.low, bar.high) |
| 调整后的影响 | 调高 → 入场更贵、离场更便宜，交易越多侵蚀越大；钳制意味着极端 bar 内实际滑点可能小于设定值。 |
| 取值范围与默认 | >= 0，控制台 0~200，默认 5（0.05%）（当前默认 `5.0`） |
| CLI 等价 | --slip-bps |
| 注意 | 报告里每笔 fill 的 slippage_bps 是钳制后按 ref 反算的实际值，不一定等于设定值。 |

### 6.4 `initial_cash`

账户起始现金（USDT），也是权益曲线与回撤计算的基准。

| 项目 | 内容 |
|---|---|
| 计算 / 生效公式 | equity = cash + Σ(持仓数量 × 收盘价)，逐 bar 校验恒等式 |
| 调整后的影响 | 只改变绝对金额与 min_notional/调仓阈值的相对比例；收益率、夏普、回撤比例基本不变。 |
| 取值范围与默认 | > 0，默认 10000（当前默认 `10000.0`） |
| CLI 等价 | --initial-cash |
| 注意 | — |

### 6.5 `max_position_weight`

单个标的目标仓位占权益的上限，截断策略发来的 target_weight。

| 项目 | 内容 |
|---|---|
| 计算 / 生效公式 | target_w = min(signal.target_weight, max_position_weight)，随后若 equal_weight 再除以标的数 |
| 调整后的影响 | 调低 → 仓位更轻、收益与回撤同步缩小；调高 → 更激进。 |
| 取值范围与默认 | (0, 1]，默认 0.95（当前默认 `0.95`） |
| CLI 等价 | --max-position-weight |
| 注意 | 它是权益比例，不是杠杆倍数；本系统不允许现金为负。 |

### 6.6 `min_notional`

单笔订单最小名义成交额（USDT），低于此值直接拒单；同时是调仓阈值的下限。

| 项目 | 内容 |
|---|---|
| 计算 / 生效公式 | if notional < min_notional → 拒单；threshold = max(min_notional, equity × rebalance_threshold_bps / 10000) |
| 调整后的影响 | 调高 → 小额调仓被吞掉、成交数减少；过小会产生大量碎单。 |
| 取值范围与默认 | >= 0，默认 10（当前默认 `10.0`） |
| CLI 等价 | --min-notional |
| 注意 | 即使把 rebalance_threshold_bps 设为 0，min_notional 仍会拦住小额订单。 |

### 6.7 `rebalance_threshold_bps`

调仓死区，单位「权益的基点」。目标名义额与当前名义额之差的绝对值小于阈值就不下单。

| 项目 | 内容 |
|---|---|
| 计算 / 生效公式 | delta = 目标名义额 - 当前名义额；if \|delta\| < max(min_notional, equity × bps/10000) → 不下单 |
| 调整后的影响 | 调小 → 价格轻微波动就调仓、换手率和手续费上升；调大 → 持仓更钝化、跟踪目标权重更慢。默认 100 bps = 权益的 1%。 |
| 取值范围与默认 | [0, 10000]，默认 100（当前默认 `100.0`） |
| CLI 等价 | --rebalance-bps |
| 注意 | 这是参数网格里常见的待优化项；把它设成 0 并不等于「每根 bar 都调」，仍受 min_notional 约束。 |

### 6.8 `position_sizing`

多标的资金分配方式。策略对每根 bar 的每个标的都会独立发信号，因此必须明确目标权重是「组合级」还是「单标的级」。

| 项目 | 内容 |
|---|---|
| 计算 / 生效公式 | equal_weight: target_w /= 标的数；per_symbol: 不除（legacy 行为） |
| 调整后的影响 | equal_weight 下双标的各占约一半，消除超配与现金不足拒单；per_symbol 会请求约 N 倍权益并产生大量拒单（缺陷 D-08 的复现开关）。 |
| 取值范围与默认 | equal_weight \| per_symbol，默认 equal_weight（当前默认 `"equal_weight"`） |
| CLI 等价 | --position-sizing |
| 注意 | 验收 F-22 用同 seed 双标的实测：per_symbol 出现 158 次现金拒单，equal_weight 降到 0。除非专门复现该缺陷，请保持默认。 |

### 6.9 `fill_price`

成交参考价模式。信号在 N 收盘产生，订单在 N+1 根 bar 撮合，永远不使用信号当根的价格。

| 项目 | 内容 |
|---|---|
| 计算 / 生效公式 | next_open: ref = bar.open，fill.ts = bar.open_time；close: ref = bar.close，fill.ts = bar.close_time |
| 调整后的影响 | close 模式把成交推迟到下一根 bar 的收盘价近似，成交序列与持仓时长都会变；成本模型其余部分完全相同。 |
| 取值范围与默认 | next_open \| close，默认 next_open（当前默认 `"next_open"`） |
| CLI 等价 | --fill-price |
| 注意 | D-09 曾修复 close 模式把成交时间戳错标在开盘的问题；回测与 paper 共用同一 handler，两种模式信号序列一致。 |

### 6.10 `allow_short`

撮合层做空总开关。关闭时 SHORT 信号被降级为 FLAT，且卖出数量不能超过当前持仓。

| 项目 | 内容 |
|---|---|
| 计算 / 生效公式 | if direction == SHORT and not allow_short → direction = FLAT；SELL 时 qty = min(qty, 持有量) |
| 调整后的影响 | 开启后，factor_combo 的负分信号才能真正建立空头仓位；其他三个策略本身不发 SHORT，开启也无效。 |
| 取值范围与默认 | True / False，默认 False（当前默认 `false`） |
| CLI 等价 | --allow-short（布尔开关，无参数值） |
| 注意 | 需要两层同时打开：策略层 allow_short_signals=True + 成本层 allow_short=True。 |

## 7. 可直接复制的调参配方

把下面 `--params` 的 JSON 粘到 CLI，或在实验室里照着勾选；配方只用于演示参数如何组合，不构成任何投资建议。

### A · 保守趋势（只做强趋势）

单一趋势因子 + 门控，高开仓阈值 + 滞回区间，交易少、过滤震荡。

```bash
python -m quantbt.cli backtest --config config/backtest.example.json \
  --strategy factor_combo --bars 2000 \
  --params '{"factors":["ema_trend","adx_gate"],"rule":"weighted","entry_threshold":0.35,"exit_threshold":0.05,"weights":{"ema_trend":1.0},"factor_params":{"ema_trend":{"fast":12,"slow":48},"adx_gate":{"adx_min":25,"weak_multiplier":0.2}}}' \
  -o artifacts/lab_manual_recipe
```

成本系数建议：默认成本；可把 rebalance_threshold_bps 调到 200 降低换手。

### B · 均值回归双因子投票

两个逆势因子投票；注意 vote 下 weights 不生效，想让 RSI 话语权更大请改用 weighted。

```bash
python -m quantbt.cli backtest --config config/backtest.example.json \
  --strategy factor_combo --bars 2000 \
  --params '{"factors":["rsi_reversion","bollinger"],"rule":"vote","entry_threshold":0.15,"exit_threshold":0.0,"weights":{"rsi_reversion":2.0},"factor_params":{"bollinger":{"k":1.5}}}' \
  -o artifacts/lab_manual_recipe
```

成本系数建议：fee_taker_bps=20、slippage_bps=8 用于检验成本敏感度。

### C · 突破 + 动量（最强信号）

any 只取绝对值最大的分数，配合 0.5 阈值只做强突破。

```bash
python -m quantbt.cli backtest --config config/backtest.example.json \
  --strategy factor_combo --bars 2000 \
  --params '{"factors":["donchian","momentum"],"rule":"any","entry_threshold":0.5,"exit_threshold":0.1,"factor_params":{"donchian":{"period":24},"momentum":{"period":20,"scale_pct":2.0}}}' \
  -o artifacts/lab_manual_recipe
```

成本系数建议：max_position_weight=0.8 控制单笔暴露。

### D · 允许做空（两层开关都要开）

加权综合分为负且低于 -entry_threshold 时建立空头；趋势与回归因子互相制衡。

```bash
python -m quantbt.cli backtest --config config/backtest.example.json \
  --strategy factor_combo --bars 2000 \
  --params '{"factors":["ema_trend","rsi_reversion"],"rule":"weighted","entry_threshold":0.2,"weight":0.9,"allow_short_signals":true}' \
  -o artifacts/lab_manual_recipe
```

成本系数建议：allow_short=true（否则 SHORT 被降级为 FLAT）。

## 8. 方案对比与参数网格

- **加入对比清单 → 运行全部对比**：把多套参数攒起来顺序执行，结果表并排比较总收益 / 夏普 / 最大回撤 / 交易数 / 手续费；点运行 ID 可跳到总览看权益曲线与逐笔成交。
- **参数网格**：填 `{"entry_threshold":[0.1,0.3]}` 这类 JSON，服务端转成 `--grid ... --run-grid`。每个组合单独跑一次并单独计算 `config_hash`，结果表按夏普降序；网格里某组参数非法会单列显示失败原因，不影响其他组。
- **Walk-forward / 成本压力**：分别检验样本外稳健性与成本敏感度，结果写入 `result.json` 的 `research` 字段。

> 网格按样本内夏普排序，本质是在挑最会过拟合的参数。请配合 walk-forward 与成本压力一起看，不要把榜首组合直接当成可交易结论。

## 9. 常见错误与排查

| 报错 / 现象 | 原因 | 处理 |
|---|---|---|
| factor_combo: factors must be a non-empty list | 一个因子都没勾 | 至少勾选一个方向型因子；只勾 adx_gate 虽不报此错但永远不会开仓 |
| factor_combo: unknown factor 'xxx' | 因子名写错或引用了已删除的因子 | 从因子目录 6 个名字里选：ema_trend / rsi_reversion / bollinger / momentum / donchian / adx_gate |
| factor_combo: duplicate factors | factors 列表里出现重复项 | 去掉重复；界面勾选不会产生重复，手填 --params 时要注意 |
| factor_combo: rule must be weighted / vote / any | 组合规则取值非法 | 只用这三个字符串，大小写敏感 |
| factor_combo: need 0 <= exit_threshold <= entry_threshold <= 1 | 阈值越界或平仓阈值高于开仓阈值 | 把 exit_threshold 调到 <= entry_threshold，且 entry_threshold > 0 |
| factor ema_trend: require fast < slow | 快线周期不小于慢线 | 把 fast 调小或 slow 调大 |
| factor rsi_reversion: need 0 < oversold < 50 < overbought < 100 | RSI 阈值区间非法 | oversold 在 (0,50)、overbought 在 (50,100) |
| ema_trend: fast/slow must be ints / period must be int >= 2 | 周期填了小数或字符串 | 周期类参数必须是整数 |
| unsupported interval / data path must be an existing file inside the project | 周期或 CSV 路径非法 | 周期用下拉里的值；CSV 必须是项目目录内已存在的文件 |
| 运行成功但交易数为 0 | 常见三类：预热期太长、开仓阈值过高、只勾了门控因子 | 先用默认参数跑通，再逐项收紧；查看 signals.jsonl 里 factor score 的量级 |
| 大量 insufficient cash 拒单 | 误设 position_sizing=per_symbol 或仓位上限过高 | 改回 equal_weight；这是缺陷 D-08 的 legacy 行为 |

## 10. 关键机制与边界

- 因子分数统一钳制在 [-1, +1]；门控因子分数恒为 0，只通过 gate 乘数影响综合分。
- 综合分先按规则合成，再乘以所有门控的连乘 gate，最后 clamp 到 [-1,+1]；与 entry_threshold / exit_threshold 比较的是这个最终值。
- target_weight 到成交还有三段：max_position_weight 截断 → equal_weight 按标的数均分 → 调仓死区过滤；任一环节都可能让信号不产生订单。
- 所有指标都是增量式、只吃已可见的 bar；信号在 N 收盘产生、N+1 开盘成交，末根 bar 的信号被丢弃，结构上无法读到未来数据。
- 每次运行的配置会写入 config_hash；参数网格里每个组合单独计算哈希，便于追溯与复现。
- 内置合成数据只用于功能验证；严肃结论请接交易所官方归档（见 docs/DATA_SOURCES.md）。撮合保真度为 BAR_APPROX，不是 tick/L2。

## 11. 免责声明

以上内容基于公开数据和量化分析，仅供参考，不构成投资建议。市场有风险，投资需谨慎。任何投资决策应结合个人风险承受能力、资金状况和投资目标独立判断，必要时咨询持牌专业机构。过往表现不预示未来收益。本系统零真实下单、零 API Key、零交易账户；paper 模式只产生信号与本地模拟持仓。

---

相关文档：`docs/PRD.md`（验收基准）· `docs/USAGE.md` §11（CLI 等价写法）· `docs/DATA_SOURCES.md`（可靠数据）· `docs/ACCEPTANCE.md`（逐条验收结果）。
