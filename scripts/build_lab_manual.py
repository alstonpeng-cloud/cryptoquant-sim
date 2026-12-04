"""Generate the strategy-lab operating manual from the code's own definitions.

    python scripts/build_lab_manual.py

Outputs:
  docs/LAB_MANUAL.md        - plain Markdown, also readable in the console's
                              "docs" tab and embedded in the static snapshot
  artifacts/lab_manual.html - styled standalone HTML with a table of contents

The definitions come from quantbt.param_docs (+ list_strategies /
factor_catalogue / DEFAULT_CONFIG), so adding a knob without a definition is
caught by tests/test_manual.py and by acceptance check F-23.
"""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantbt.core.config import DEFAULT_CONFIG  # noqa: E402
from quantbt.param_docs import (  # noqa: E402
    COST_DOCS, ERROR_DOCS, FACTOR_DOCS, FLOW_DOCS, MANUAL_NOTES,
    RECIPES, RULE_DOCS, RUN_DOCS, STRATEGY_DOCS,
)
from quantbt.strategy import factor_catalogue, list_strategies  # noqa: E402

MD_OUT = ROOT / "docs" / "LAB_MANUAL.md"
HTML_OUT = ROOT / "artifacts" / "lab_manual.html"


def j(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False)


def cell(v: Any) -> str:
    """Escape a Markdown table cell (pipes would split the row)."""
    return str(v).replace("|", r"\|").replace("\n", " ")


def table(headers: List[str], rows: List[List[Any]]) -> List[str]:
    out = ["| " + " | ".join(cell(h) for h in headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    out += ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    return out + [""]


def md_lines() -> List[str]:
    L: List[str] = []
    strategies = list_strategies()
    factors = factor_catalogue()
    cost_defaults = DEFAULT_CONFIG["cost"]

    L += [
        "# 策略实验室操作手册",
        "",
        "> **CryptoQuant Sim v1.1 · 基准 `docs/PRD.md` v1.1**。本手册由 "
        "`scripts/build_lab_manual.py` 从 `quantbt/param_docs.py`、策略注册表、因子目录与 "
        "`DEFAULT_CONFIG` **自动生成**，请勿手工编辑；改定义请改源码后重新运行生成命令。",
        "",
        "覆盖：4 个策略的全部 24 个参数、6 个因子的全部 14 个参数、"
        "3 种组合规则、10 个成本/仓位系数、9 个通用运行项，以及操作流程、配方与排错。",
        "",
        "```bash",
        "python scripts/web_console.py --port 8765   # 打开控制台 → 左侧「策略实验室」",
        "python scripts/build_lab_manual.py          # 重新生成本手册",
        "```",
        "",
        "## 1. 六步操作流程",
        "",
    ]
    L += table(["步骤", "操作说明"], [[a, b] for a, b in FLOW_DOCS])
    L += [
        "界面分区：① 策略 / 因子 / 系数　② 成本 / 仓位系数　③ 数据 / 区间 / 研究选项　"
        "④ 运行与方案对比　⑤ 对比结果与参数网格　⑥ 运行日志（可核对实际 CLI 命令）。",
        "",
    ]

    # ------------------------------------------------------------ run knobs
    L += ["## 2. 通用运行项（9 项）", ""]
    L += table(["界面字段", "定义", "默认值 / 取值", "CLI 等价"],
               [[k, v["definition"], v["default"], v["cli"]]
                for k, v in RUN_DOCS.items()])

    # ---------------------------------------------------------- strategies
    L += ["## 3. 四个策略（逐参数定义）", ""]
    for i, s in enumerate(strategies, 1):
        name = s["name"]
        doc = STRATEGY_DOCS[name]
        L += [f"### 3.{i} `{name}` — {s['label']}", "",
              s["description"], ""]
        L += table(["项目", "内容"], [
            ["入场条件", s["entry"]],
            ["离场条件", s["exit"]],
            ["持仓方向", s["position"]],
            ["预热长度", f"{s['warmup_rule']}（默认参数下 = {s['warmup_bars']} 根 bar，预热期只发 FLAT）"],
            ["取值约束", s["bounds"]],
        ])
        L += ["**参数**", ""]
        L += table(["参数", "定义（界面灰色小字同此）", "默认值", "类型"],
                   [[k, s["param_schema"][k].get("help", ""),
                     j(s["defaults"][k]), s["param_schema"][k]["type"]]
                    for k in s["defaults"]])
        if name == "factor_combo":
            L += [
                f"默认因子集：`{j(s['defaults']['factors'])}`；"
                "切换策略会重置为该策略默认值，手填 `--params` 时注意因子名不可重复。",
                "",
            ]

    # -------------------------------------------------------------- factors
    L += ["## 4. 六个因子（逐参数定义）", "",
          "每个因子输出一个 `[-1, +1]` 的分数：`+1` 最强看多、`-1` 最强看空、`0` 中性。"
          "所有指标增量式计算，只读已经收盘的 bar。", ""]
    for i, f in enumerate(factors, 1):
        d = FACTOR_DOCS[f["name"]]
        L += [f"### 4.{i} `{f['name']}` — {d['label']}（{d['family']}）", "",
              d["description"], "",
              "```text", d["formula"], "```", ""]
        L += table(["项目", "内容"], [
            ["分数范围", d["score_range"]],
            ["预热长度", d["warmup"]],
            ["默认参数", j(f["defaults"])],
            ["是否方向因子", "否（门控，只降权）" if f["is_gate"] else "是"],
            ["注意事项", d["caveat"] or "—"],
        ])
        L += ["**参数**", ""]
        L += table(["参数", "定义", "默认值"],
                   [[k, d["param_docs"][k], j(v)] for k, v in f["defaults"].items()])

    # ---------------------------------------------------------------- rules
    L += ["## 5. 组合规则与分数合成", "",
          "综合分 = 规则合成结果 × 所有门控因子的 `gate` 连乘，最后 clamp 到 `[-1,+1]`；"
          "与 `entry_threshold` / `exit_threshold` 比较的是这个最终值。", ""]
    L += table(["规则", "公式", "含义", "适用场景"],
               [[k, v["formula"], v["meaning"], v["use"]]
                for k, v in RULE_DOCS.items()])
    L += [
        "**从分数到成交的完整链路**（任何一步都可能让信号不产生订单）：",
        "",
        "```text",
        "因子分数 [-1,+1] → 组合规则 → × gate → clamp → 与 entry/exit_threshold 比较 → Signal(target_weight)",
        "  → min(target_weight, max_position_weight) → equal_weight 时 ÷ 标的数 → 目标名义额",
        "  → |目标-当前| < max(min_notional, equity×rebalance_threshold_bps/10000) 则丢弃",
        "  → Order → 下一根 bar 撮合（next_open / close 参考价 + bps 滑点 + 双边手续费）→ Fill → Trade",
        "```",
        "",
    ]

    # ----------------------------------------------------------------- cost
    L += ["## 6. 成本 / 仓位系数（10 项逐条定义）", ""]
    for i, (key, v) in enumerate(COST_DOCS.items(), 1):
        L += [f"### 6.{i} `{key}`", "",
              v["definition"], ""]
        L += table(["项目", "内容"], [
            ["计算 / 生效公式", v["formula"]],
            ["调整后的影响", v["effect"]],
            ["取值范围与默认", f"{v['range']}（当前默认 `{j(cost_defaults[key])}`）"],
            ["CLI 等价", v["cli"]],
            ["注意", v["caveat"] or "—"],
        ])

    # -------------------------------------------------------------- recipes
    L += ["## 7. 可直接复制的调参配方", "",
          "把下面 `--params` 的 JSON 粘到 CLI，或在实验室里照着勾选；配方只用于演示参数如何组合，"
          "不构成任何投资建议。", ""]
    for r in RECIPES:
        L += [f"### {r['label']}", "", r["note"], "",
              "```bash",
              "python -m quantbt.cli backtest --config config/backtest.example.json \\",
              "  --strategy factor_combo --bars 2000 \\",
              f"  --params '{r['json']}' \\",
              "  -o artifacts/lab_manual_recipe",
              "```", "",
              f"成本系数建议：{r['cost']}。", ""]

    # ---------------------------------------------------------- grid/compare
    L += [
        "## 8. 方案对比与参数网格",
        "",
        "- **加入对比清单 → 运行全部对比**：把多套参数攒起来顺序执行，结果表并排比较"
        "总收益 / 夏普 / 最大回撤 / 交易数 / 手续费；点运行 ID 可跳到总览看权益曲线与逐笔成交。",
        "- **参数网格**：填 `{\"entry_threshold\":[0.1,0.3]}` 这类 JSON，服务端转成 "
        "`--grid ... --run-grid`。每个组合单独跑一次并单独计算 `config_hash`，结果表按夏普降序；"
        "网格里某组参数非法会单列显示失败原因，不影响其他组。",
        "- **Walk-forward / 成本压力**：分别检验样本外稳健性与成本敏感度，结果写入 "
        "`result.json` 的 `research` 字段。",
        "",
        "> 网格按样本内夏普排序，本质是在挑最会过拟合的参数。请配合 walk-forward 与成本压力一起看，"
        "不要把榜首组合直接当成可交易结论。",
        "",
    ]

    # --------------------------------------------------------------- errors
    L += ["## 9. 常见错误与排查", ""]
    L += table(["报错 / 现象", "原因", "处理"], [list(x) for x in ERROR_DOCS])

    # ---------------------------------------------------------------- notes
    L += ["## 10. 关键机制与边界", ""]
    for n in MANUAL_NOTES:
        L += [f"- {n}"]
    L += [
        "",
        "## 11. 免责声明",
        "",
        "以上内容基于公开数据和量化分析，仅供参考，不构成投资建议。市场有风险，投资需谨慎。"
        "任何投资决策应结合个人风险承受能力、资金状况和投资目标独立判断，必要时咨询持牌专业机构。"
        "过往表现不预示未来收益。本系统零真实下单、零 API Key、零交易账户；"
        "paper 模式只产生信号与本地模拟持仓。",
        "",
        "---",
        "",
        "相关文档：`docs/PRD.md`（验收基准）· `docs/USAGE.md` §11（CLI 等价写法）· "
        "`docs/DATA_SOURCES.md`（可靠数据）· `docs/ACCEPTANCE.md`（逐条验收结果）。",
        "",
    ]
    return L


# --------------------------------------------------------------- md -> html
_INLINE_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def inline(text: str) -> str:
    """Escape, then apply a deliberately small inline Markdown subset."""
    out = html.escape(text, quote=False)
    out = _INLINE_CODE.sub(lambda m: "<code>" + m.group(1) + "</code>", out)
    out = _BOLD.sub(lambda m: "<strong>" + m.group(1) + "</strong>", out)
    out = _LINK.sub(lambda m: '<a href="' + m.group(2) + '">' + m.group(1) + "</a>", out)
    return out


def split_row(line: str) -> List[str]:
    return [c.strip().replace(r"\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def render_html(lines: List[str]) -> Tuple[str, List[Tuple[str, str]]]:
    body: List[str] = []
    toc: List[Tuple[str, str]] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line.startswith("```"):
            lang = line[3:].strip()
            i += 1
            buf: List[str] = []
            while i < n and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            body.append('<pre class="code"><code>' + html.escape("\n".join(buf)) +
                        "</code></pre>" + (f"<!-- {lang} -->" if lang else ""))
            continue
        if line.startswith("|") and i + 1 < n and re.match(r"^\|[\s:|-]+\|$", lines[i + 1]):
            head = split_row(line)
            i += 2
            rows: List[List[str]] = []
            while i < n and lines[i].startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            body.append("<table><thead><tr>" +
                        "".join("<th>" + inline(c) + "</th>" for c in head) +
                        "</tr></thead><tbody>" +
                        "".join("<tr>" + "".join("<td>" + inline(c) + "</td>" for c in r) +
                                "</tr>" for r in rows) +
                        "</tbody></table>")
            continue
        m = re.match(r"^(#{1,3})\s+(.*)$", line)
        if m:
            level = len(m.group(1))
            title = inline(m.group(2))
            slug = "sec-" + str(len(toc) + 1)
            if level == 2:
                toc.append((slug, m.group(2)))
            body.append(f'<h{level} id="{slug}">{title}</h{level}>')
            i += 1
            continue
        if line.startswith("> "):
            buf = []
            while i < n and lines[i].startswith("> "):
                buf.append(lines[i][2:])
                i += 1
            body.append("<blockquote>" + inline(" ".join(buf)) + "</blockquote>")
            continue
        if line.startswith("- "):
            buf = []
            while i < n and lines[i].startswith("- "):
                buf.append(lines[i][2:])
                i += 1
            body.append("<ul>" + "".join("<li>" + inline(x) + "</li>" for x in buf) + "</ul>")
            continue
        if line.strip() == "---":
            body.append("<hr>")
            i += 1
            continue
        if not line.strip():
            i += 1
            continue
        buf = [line]
        i += 1
        while i < n and lines[i].strip() and not re.match(r"^(#{1,3}\s|```|\||>|-\s|---)", lines[i]):
            buf.append(lines[i])
            i += 1
        body.append("<p>" + inline(" ".join(buf)) + "</p>")
    return "\n".join(body), toc


CSS = """
:root{--bg:#f4f6fa;--panel:#fff;--panel2:#fafbfd;--ink:#17212f;--muted:#6b7789;
--line:#e3e8f0;--brand:#1f4e79;--brand2:#2b6cb0;--code-bg:#eef2f8}
@media (prefers-color-scheme:dark){:root{--bg:#11161e;--panel:#1a212c;--panel2:#202936;
--ink:#e8eef7;--muted:#9aa8bb;--line:#2b3646;--brand:#7db3ef;--brand2:#5b9bea;--code-bg:#151c26}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.75 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
.wrap{display:grid;grid-template-columns:250px minmax(0,1fr);max-width:1320px;margin:0 auto;gap:28px;padding:28px}
.toc{position:sticky;top:28px;align-self:start;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px;max-height:calc(100vh - 56px);overflow:auto}
.toc b{display:block;font-size:12px;color:var(--muted);margin-bottom:10px;letter-spacing:.5px}
.toc a{display:block;color:var(--muted);text-decoration:none;font-size:12.5px;padding:5px 8px;border-radius:6px}
.toc a:hover{background:var(--panel2);color:var(--brand2)}
article{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:30px 34px;min-width:0}
h1{font-size:25px;margin:0 0 12px;color:var(--brand2)}
h2{font-size:19px;margin:34px 0 14px;padding-bottom:8px;border-bottom:1px solid var(--line)}
h3{font-size:15.5px;margin:24px 0 10px;color:var(--brand2)}
p{margin:10px 0}
blockquote{margin:14px 0;padding:11px 15px;background:var(--panel2);border-left:3px solid var(--brand2);border-radius:0 8px 8px 0;color:var(--muted);font-size:13px}
table{width:100%;border-collapse:collapse;font-size:12.5px;margin:12px 0 18px;display:block;overflow-x:auto}
th{text-align:left;color:var(--muted);font-size:11.5px;padding:9px 10px;border-bottom:1px solid var(--line);white-space:nowrap;background:var(--panel2)}
td{padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:top;min-width:90px}
tr:last-child td{border-bottom:0}
tr:hover td{background:var(--panel2)}
code{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;background:var(--code-bg);padding:1px 5px;border-radius:4px}
pre.code{background:var(--code-bg);border:1px solid var(--line);border-radius:9px;padding:14px 16px;overflow:auto;font:12px/1.7 ui-monospace,SFMono-Regular,Consolas,monospace;white-space:pre-wrap;word-break:break-word}
pre.code code{background:none;padding:0;font-size:12px}
ul{padding-left:22px}li{margin:5px 0}
hr{border:0;border-top:1px solid var(--line);margin:26px 0}
.meta{font-size:12px;color:var(--muted);margin-top:30px;border-top:1px solid var(--line);padding-top:14px}
@media(max-width:900px){.wrap{grid-template-columns:1fr;padding:16px}.toc{position:static;max-height:none}article{padding:20px}}
@media print{.toc{display:none}.wrap{display:block;padding:0}article{border:0;padding:0}body{background:#fff;color:#000}}
"""


def build_html(lines: List[str]) -> str:
    body, toc = render_html(lines)
    nav = "".join(f'<a href="#{slug}">{html.escape(title)}</a>' for slug, title in toc)
    return ("<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>策略实验室操作手册 · CryptoQuant Sim</title>\n<style>" + CSS + "</style>\n"
            "</head>\n<body>\n<div class=\"wrap\">\n<nav class=\"toc\"><b>目录</b>" + nav +
            "</nav>\n<article>\n" + body +
            "\n<div class=\"meta\">由 <code>scripts/build_lab_manual.py</code> 从代码定义自动生成 · "
            "CryptoQuant Sim v1.1 · 零真实下单</div>\n</article>\n</div>\n</body>\n</html>\n")


def main() -> int:
    lines = md_lines()
    MD_OUT.write_text("\n".join(lines), encoding="utf-8")
    HTML_OUT.parent.mkdir(parents=True, exist_ok=True)
    HTML_OUT.write_text(build_html(lines), encoding="utf-8")
    print(f"manual markdown -> {MD_OUT} ({MD_OUT.stat().st_size} bytes)")
    print(f"manual html     -> {HTML_OUT} ({HTML_OUT.stat().st_size} bytes)")
    print(f"coverage        -> {len(list_strategies())} strategies / "
          f"{len(factor_catalogue())} factors / {len(COST_DOCS)} coefficients / "
          f"{len(RUN_DOCS)} run options / {len(RULE_DOCS)} rules")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
