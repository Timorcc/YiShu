"""清洗器测试：fixture 全部取自真实语料（或按其变体合成），离线运行。

断言核心是设计文档的三条纪律：
1. 爻符零误伤（′ ″ O X 、、 、． ．．）——白名单思维；
2. 每条删除都留行号（removed_lines 与 fixture 行号精确对账）；
3. 存疑只报告不动文（第又十五 / 辰士）——宁漏勿错。
"""

import re

# 逐行构造 fixture，行号 = 索引+1，与 cleaner 的行号口径一致，可精确对账。
LINES = [
    "",                                                  # 1  前导空行（待裁）
    "增 删 卜 易",                                        # 2  书名页
    "[宋]野鹤老人  著",                                   # 3  署名变体（带[宋]）
    "",                                                  # 4  空行（连续于裁剪逻辑）
    "录入者言",                                          # 5  转录块起点
    "学易久了，觉得占卜，只是一种分析问题的方法。",       # 6  转录者内容（非原书）
    "HYPERLINK \"mailto:x@y.com\" x@y.com",              # 7  HYPERLINK 行（在转录块内）
    "",                                                  # 8  转录块内空行
    "\x0c目    录",                                      # 9  目录起点（带 \x0c 前缀）
    "八卦章第一………………………………………………（8）",                # 10 目录点线行
    "增删卜易卷之一",                                    # 11 内容锚点（必须保留）
    "野  鹤  老  人  著",                                # 12 卷首署名
    "楚江李  坦我平鉴定",                                # 13 卷首署名
    "湖南李文辉觉子增删男婿陈文吉茂生茹芝山秀仝校",        # 14 卷首署名
    "八卦章第一",                                        # 15 正文章标题（保留）
    "乾为父、震为长男、坎为中男、艮为少男",               # 16 正文（保留）
    "    乾三连“三”连得三爻俱是单，为乾卦。",              # 17 缩进正文（归一化）
    "占卦时．首先将三个铜钱平入于手心",                   # 18 孤立 ．（句号误用→修）
    "    一个背，两个字，称作“单”．画乍“  ′ ”为少阳。",    # 19 ．+画乍+爻符′
    "    三个背，没有字，称阼“重”，画作“O”为老阳，是变爻。",  # 20 称阼+爻符O
    "坤官八卦：(属土)",                                  # 21 坤官→坤宫（锚定行首）
    "    父母辰士′应 妻财寅木″世",                       # 22 辰士（存疑）+爻符′ ″
    "四时旺相章第又十五",                                # 23 存疑章标题
    "    妻财辰土、、应  \t兄弟卯木、、\t\t子孙午火、．\t官鬼午火X",  # 24 系统B爻符 、、 、． + X + tab
    "  妻财亥水．．",                                     # 25 系统B爻符 ．．（保护）
    "PAGE  ",                                            # 26 PAGE 域残留
    "",                                                  # 27 空行（段落分隔，保留1个）
    "",                                                  # 28 连续空行（删）
    "增删卜易  更多易学资源： HYPERLINK \"http://x.com\" x.com 品易轩收集整理",  # 29 书尾广告
    "增删卜易卷之二",                                    # 30 第二卷锚点（保留）
    "野鹤老人著，楚江李坦我鉴定",                        # 31 卷四式合并署名
    "婿阵之吉茂生男茹芝山秀",                            # 32 卷四式断行署名
    "谒贵求财章第六十九",                                # 33 正文章标题
    "五行相生章第十—",                                   # 34 破折号误录（修）
    "余野鹤老人曰：彼与我共学易。",                       # 35 正文含"野鹤老人"（不可误删）
    "",                                                  # 36 尾部空行（裁）
]
FIXTURE = "\n".join(LINES)

from core.corpus.cleaning import Cleaner  # noqa: E402


def clean():
    return Cleaner().clean(FIXTURE)


def test_structure_blocks_removed_but_content_anchors_kept():
    """转录块/目录块删除，卷锚点与正文全部保留。"""
    result = clean()
    text = result.text
    assert "录入者言" not in text
    assert "学易久了" not in text
    assert "目" not in text.split("\n")[0]  # 输出第一行就是卷一锚点（首部空行已裁）
    assert "八卦章第一…" not in text  # 目录点线行没了
    assert "增删卜易卷之一" in text  # 内容锚点保留
    assert "增删卜易卷之二" in text
    assert "八卦章第一" in text  # 正文章标题还在
    assert text.strip().startswith("增删卜易卷之一")


def test_hyperlink_and_page_and_ad_removed():
    result = clean()
    assert "HYPERLINK" not in result.text
    assert "品易轩" not in result.text  # 广告行整行删除
    assert "PAGE" not in result.text


def test_boilerplate_removed_all_variants():
    """五种署名变体（书名页/[宋]版/标准三行/卷四合并/卷四断行）全删。"""
    result = clean()
    assert "增 删 卜 易" not in result.text
    assert "[宋]" not in result.text
    assert "坦我平鉴定" not in result.text
    assert "湖南李文辉" not in result.text
    assert "茹芝山秀" not in result.text
    # 误伤防护：正文长句含"野鹤老人"必须保留
    assert "余野鹤老人曰" in result.text


def test_whitespace_normalized():
    result = clean()
    assert "    乾三连" not in result.text
    assert "\t" not in result.text
    assert "妻财辰土、、应 兄弟卯木、、 子孙午火、．" in result.text  # tab→单空格


def test_fullwidth_dot_lone_fixed_but_yin_yao_protected():
    """孤立 ． → 句号（18 处句号误用的缩影）；与 、/． 相邻的阴爻 ． 保护。"""
    result = clean()
    assert "占卦时。首先" in result.text  # 18 行：修
    assert "“单”。画作“ ′ ”为少阳" in result.text  # 19 行：． 已修，且空白归一化后引号内双空格→单空格
    assert "、“ 。" not in result.text  # 24 行 、． 中的 ． 不许被替换
    assert "子孙午火、．" in result.text  # 24 行爻符组合完好
    assert "妻财亥水．．" in result.text  # 25 行爻符组合完好
    assert result.report.rule_stats["normalize_punct"] == 2  # 只修 18/19 两行


def test_certain_typos_fixed():
    result = clean()
    assert "画作“ ′ ”为少阳" in result.text  # 画乍→画作（空白归一化后为单空格）
    assert "称作“重”" in result.text  # 称阼→称作
    assert "坤宫八卦：(属土)" in result.text  # 坤官→坤宫
    assert "五行相生章第十一" in result.text  # 第十—→第十一
    assert "画乍" not in result.text and "称阼" not in result.text and "坤官" not in result.text
    # 2026-12-26 用户裁决确认的"士→土"升级为确定修复：
    assert "父母辰土′应 妻财寅木″世" in result.text  # 辰士→辰土（22 行）
    # "第又十五"必须保留原文："又"是原书编号体例（同号复用），不是错字（P-004 撤销记录）
    assert "四时旺相章第又十五" in result.text
    assert result.report.rule_stats["fix_typos"] == 5  # 4 原有 + 辰士（第又十五修复已撤销）


def test_suspicious_reported_but_text_unchanged():
    """存疑机制回归验证：原 9 条已裁决升级为确定修复；用合成样例验证机制本身仍在工作。"""
    result = clean()
    assert result.report.suspicious == []  # 裁决后存疑表为空，不再上报
    # 注入合成存疑模式：验证"只报告不动文"的机制未被误删
    # 注意必须改模块级变量（规则函数读模块 global），不是 Cleaner 类属性
    import core.corpus.cleaning as cleaning_mod

    saved = cleaning_mod._SUSPICIOUS_PATTERNS
    cleaning_mod._SUSPICIOUS_PATTERNS = [(re.compile("塔罗牌"), "合成测试用存疑模式")]
    try:
        r2 = Cleaner().clean("正文中出现了塔罗牌三个字")
        assert "塔罗牌" in r2.text  # 不动文
        assert len(r2.report.suspicious) == 1
        assert r2.report.rule_stats["collect_suspicious"] == 1
    finally:
        cleaning_mod._SUSPICIOUS_PATTERNS = saved


def test_yao_symbols_all_survive():
    """白名单核心断言：所有爻符写法一处不丢。"""
    result = clean()
    for sym in ("′", "″", "O", "X", "、、", "、．", "．．"):
        assert sym in result.text, f"爻符 {sym} 被误伤！"


def test_removed_lines_exact_bookkeeping():
    """removed_lines 与 fixture 行号精确对账（审计闭环）。"""
    result = clean()
    removed = set(result.report.removed_lines)
    expected = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 26, 28, 29, 31, 32, 36}
    assert removed == expected


def test_rule_stats_counts():
    result = clean()
    stats = result.report.rule_stats
    assert stats["strip_control_chars"] == 1  # 第 9 行的 \x0c
    assert stats["remove_hyperlink"] == 2  # 第 7/29 行
    assert stats["remove_transcriber_block"] == 3  # 5/6/8（7 已被 hyperlink 先删）
    assert stats["remove_toc_block"] == 2  # 9/10
    assert stats["remove_boilerplate"] == 7  # 2/3/12/13/14/31/32
    assert stats["remove_page_marks"] == 1
    assert stats["collapse_blank_runs"] == 4  # 1/4（前导连空裁剪）/28/36


def test_no_blank_at_ends_and_single_separators():
    """首尾无空行；正文中间连续空行收敛为单个段落分隔。"""
    result = clean()
    out_lines = result.text.split("\n")
    assert out_lines[0].strip() != "" and out_lines[-1] == ""  # 末尾恰一个换行
    joined = result.text
    assert "\n\n\n" not in joined  # 不存在双空行
    assert "\n\n" + "增删卜易卷之二" in joined  # 27 行的段落分隔保留了一个（其后 28-29 已删）


def test_missing_anchor_no_delete_conservative():
    """宁漏勿错：只有目录锚点、没有卷锚点时整块不删。"""
    text = "\n".join(["目    录", "八卦章第一……（8）", "乾为父、震为长男"])
    result = Cleaner().clean(text)
    assert "八卦章第一……（8）" in result.text  # 一个字都不删
    assert any("未删除" in why for _, why in result.report.suspicious)


def test_empty_input():
    result = Cleaner().clean("")
    assert result.text == ""  # "" split 出的唯一空行被首部裁剪收走，输出为空
