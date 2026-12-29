"""全量清洗：《增删卜易》原文 → 清洗后文本 + 审计报告。

用法：
    uv run python scripts/clean_corpus.py [--src P] [--dst P] [--report P]

产出（默认）：
    docs/corpus/增删卜易.clean.txt     清洗后正文（下一步 structure.py 的输入）
    docs/报告/cleaning_report.md      审计报告（人工抽查误伤用）

验收硬指标（打印 + 写进报告）：
- HYPERLINK / 目录点线 / PAGE 残留清零；
- 爻符守恒：′ ″ O X 及成组 ． 在清洗前后计数一致，且被删行中不含爻符
  ——任何一条不满足即非零退出，宁可不产出脏数据。
"""
import argparse
import random
import re
from pathlib import Path

from core.corpus.cleaning import Cleaner

SRC = Path("docs/corpus/增删卜易.txt")
DST = Path("docs/corpus/增删卜易.clean.txt")
REPORT = Path("docs/报告/cleaning_report.md")

# 爻符守恒清单：清洗前后逐个对计数（白名单效果的量化验证）
YAO_SYMBOLS = ["′", "″", "O", "X", "．"]
DOT_LINE_MARK = "……"  # 目录点线行的特征


def main() -> None:
    args = parse_args()
    src: Path = Path(args.src)
    dst: Path = Path(args.dst)
    report_path: Path = Path(args.report)

    original_lines = src.read_text(encoding="utf-8").split("\n")
    result = Cleaner().clean("\n".join(original_lines))
    report = result.report

    # ---- 硬验收：爻符守恒 + 被删行不含爻符 + 残留清零 -------------------------
    removed_set = set(report.removed_lines)
    removed_text = "\n".join(original_lines[n - 1] for n in sorted(removed_set))
    problems = []
    for sym in YAO_SYMBOLS:
        before, after = sum(line.count(sym) for line in original_lines), result.text.count(sym)
        if sym == "．":  # 孤立句号误用的 ． 被替换是预期；守恒口径=成组爻符
            yao_before = _yao_dot_count(original_lines)
            yao_after = _yao_dot_count(result.text.split("\n"))
            if yao_before != yao_after:
                problems.append(f"成组爻符 ． 变化：{yao_before} -> {yao_after}")
            continue
        if before != after:
            problems.append(f"爻符 {sym} 变化：{before} -> {after}")
    for sym in ("′", "″", "O", "X"):
        if sym in removed_text:
            problems.append(f"警告：被删行中发现爻符 {sym}（疑似误删卦象行！）")
    for mark, name in [("HYPERLINK", "HYPERLINK 残留"), (DOT_LINE_MARK, "目录点线"), ("PAGE", "PAGE 域")]:
        if mark in result.text:
            problems.append(f"{name} 未清零")

    # ---- 写产出 -------------------------------------------------------------
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(result.text, encoding="utf-8")

    md = build_report(src.name, dst.name, original_lines, result, removed_set, problems)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(md, encoding="utf-8")

    # ---- 摘要输出 -----------------------------------------------------------
    n_removed, n_blank_removed = len(removed_set), sum(1 for n in removed_set if original_lines[n - 1].strip() == "")
    print(f"原文 {len(original_lines)} 行 -> 清洗后 {len(result.text.splitlines())} 行（删除 {n_removed} 行，其中空行 {n_blank_removed}）")
    print(f"字符数：{sum(map(len, original_lines))} -> {len(result.text)}")
    print("规则触发：", ", ".join(f"{k}={v}" for k, v in sorted(report.rule_stats.items())))
    print(f"存疑清单：{len(report.suspicious)} 条（详见报告）")
    if problems:
        print("✗ 验收未通过：")
        for p in problems:
            print("  -", p)
        raise SystemExit(1)
    print("✓ 爻符守恒、残留清零全部通过")
    print(f"✓ 已写出：{dst} / {report_path}")


def _yao_dot_count(lines: list[str]) -> int:
    """成组爻符点（、、 、． ．． 中的 ．）计数：与顿号/点相邻的 ．。"""
    return sum(len(re.findall(r"[、．]．", line)) for line in lines)


def build_report(src_name, dst_name, original_lines, result, removed_set, problems) -> str:
    """生成审计报告 md：统计 / 删除行清单 / 存疑 / 随机修改样本。"""
    report = result.report
    out_lines = result.text.split("\n")

    rows = []
    rows.append(f"# 清洗报告：{src_name} -> {dst_name}\n")
    rows.append(f"- 原文 {len(original_lines)} 行 / {sum(map(len, original_lines))} 字符；"
                f"清洗后 {len([line for line in out_lines if line.strip()])} 个非空行 / {len(result.text)} 字符")
    rows.append(f"- 删除 {len(removed_set)} 行（含空行 {sum(1 for n in removed_set if original_lines[n-1].strip()=='')}）\n")

    rows.append("## 规则触发统计\n")
    rows.append("| 规则 | 触发数 | 说明 |")
    rows.append("|---|---|---|")
    meanings = {
        "strip_control_chars": "删除控制字符数（\\x0c 换页符等）",
        "remove_hyperlink": "删除行数（Word 链接域）",
        "remove_transcriber_block": "删除行数（录入者言整段）",
        "remove_toc_block": "删除行数（目录页）",
        "remove_boilerplate": "删除行数（书名页/卷首署名）",
        "remove_page_marks": "删除行数（PAGE 页码域）",
        "normalize_whitespace": "修改行数（空白归一化）",
        "normalize_punct": "替换处数（孤立全角点→句号）",
        "fix_typos": "替换处数（确定录错字）",
        "collect_suspicious": "报告条数（存疑不动文）",
        "collapse_blank_runs": "删除空行数（收敛/裁剪）",
    }
    for name, count in sorted(report.rule_stats.items()):
        rows.append(f"| {name} | {count} | {meanings.get(name, '')} |")
    rows.append("")

    rows.append("## 被删行审计（非空行全列）\n")
    dotted, plain = [], []
    for n in sorted(removed_set):
        text = original_lines[n - 1].strip()
        if not text:
            continue
        (dotted if DOT_LINE_MARK in text else plain).append((n, text))
    if dotted:
        rows.append(f"- 目录点线行 {len(dotted)} 条（纯排版，折叠展示；首：`{dotted[0][1][:30]}…`，末：`{dotted[-1][1][:30]}…`）")
    for n, text in plain:
        rows.append(f"- L{n}: {text[:60]}")
    rows.append("")

    rows.append("## 存疑清单（人工对照原书裁决，正文未改动）\n")
    if report.suspicious:
        for n, why in report.suspicious:
            rows.append(f"- L{n} {why}")
    else:
        rows.append("- 无")
    rows.append("")

    rows.append("## 随机修改样本（前→后，供误伤抽查）\n")
    rng = random.Random(20261226)  # 固定种子：报告可复现
    # 清洗器只删行/改行、从不重排：保留行号与输出行按序一一对应，
    # zip 逐行对账，挑出文本有变化的行作为"修改样本"。
    kept = [n for n in range(1, len(original_lines) + 1) if n not in removed_set]
    changed = [
        (n, original_lines[n - 1], new)
        for n, new in zip(kept, out_lines)
        if original_lines[n - 1].strip() != new.strip()
    ]
    samples = rng.sample(changed, min(10, len(changed))) if changed else []
    for n, before, after in samples:
        rows.append(f"- **L{n} 前**：{before.strip()[:70]}")
        rows.append(f"  **后**：{after.strip()[:70]}")
    rows.append("")

    rows.append("## 爻符守恒验证\n")
    rows.append("| 符号 | 清洗前 | 清洗后 | 说明 |")
    rows.append("|---|---|---|---|")
    yao_before = _yao_dot_count(original_lines)
    yao_after = _yao_dot_count(out_lines)
    rows.append(f"| ′ | {sum(line.count('′') for line in original_lines)} | {result.text.count('′')} | 少阳 |")
    rows.append(f"| ″ | {sum(line.count('″') for line in original_lines)} | {result.text.count('″')} | 少阴 |")
    rows.append(f"| O | {sum(line.count('O') for line in original_lines)} | {result.text.count('O')} | 老阳 |")
    rows.append(f"| X | {sum(line.count('X') for line in original_lines)} | {result.text.count('X')} | 老阴 |")
    rows.append(f"| 成组 ． | {yao_before} | {yao_after} | 阴爻点写法（、． / ．．） |")
    rows.append(f"\n被删行中爻符检查：{'✓ 无' if not any(s in ''.join(original_lines[n-1] for n in removed_set) for s in '′″OX') else '✗ 发现，需人工核查！'}")
    if problems:
        rows.append("\n## ✗ 验收问题\n")
        rows.extend(f"- {p}" for p in problems)
    return "\n".join(rows) + "\n"


def parse_args():
    parser = argparse.ArgumentParser(description="全量清洗《增删卜易》")
    parser.add_argument("--src", default=str(SRC))
    parser.add_argument("--dst", default=str(DST))
    parser.add_argument("--report", default=str(REPORT))
    return parser.parse_args()


if __name__ == "__main__":
    main()
