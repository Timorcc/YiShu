"""易经结构解析离线测试：卦标题/爻题/传文标记 + 文言引文陷阱 + 对账。

fixture 取自真实语料关键行段；全量对账由 parse_structure_yijing.py
的守恒校验承担（64 卦/386 爻题/彖 64/大象宽主语 64/文言 2）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.corpus.structure_yijing import YijingStructureParser


def parse(text: str):
    return YijingStructureParser().parse(text)


FIXTURE = """《易经》
第一卦 乾 乾为天 乾上乾下
乾：元，亨，利，贞。
初九：潜龙，勿用。
九二：见龙再田，利见大人。
象曰：天行健，君子以自强不息。
彖曰：大哉乾元，万物资始，乃统天。
文言曰："元者，善之长也。"
初九曰："潜龙勿用。" 何谓也？
九四："或跃在渊，无咎。" 何谓也？
用九：见群龙无首，吉。
第二卦 坤 坤为地 坤上坤下
坤：元，亨，利牝马之贞。彖曰：至哉坤元，万物资生，乃顺承天。
象曰：地势坤，君子以厚德载物。
初六：履霜，坚冰至。
六二：直，方，大，不习无不利。
六三：含章可贞。
六四：括囊；无咎，无誉。
六五：黄裳，元吉。
上六：战龙於野，其血玄黄。
用六：利永贞。
文言曰：坤至柔，而动也刚。
第二十三卦 剥 山地剥 艮上坤下
剥：不利有攸往。彖曰：剥，剥也，柔变刚也。
象曰：山附于地，剥；上以厚下安宅。
初六：剥牀以足，蔑贞凶。
第四卦 蒙 山水蒙 艮上坎下
蒙：亨。 匪我求童蒙。彖曰：蒙，山下有险。 象曰：山下出泉，蒙；君子以果行育德。初六：发蒙，利用刑人。
九二：包蒙吉。
六三：勿用娶女。
六四：困蒙，吝。
六五：童蒙，吉。
上九：击蒙。
序卦传
有天地，然后万物生焉。
杂卦传
乾健也，坤顺也。
"""


def test_66_sections_and_coverage():
    r = parse(FIXTURE)
    assert r.report.n_sections == 6  # fixture: 乾坤剥蒙 4 卦 + 序卦 + 杂卦
    assert r.report.line_coverage == 1.0
    kinds = [s.kind for s in r.sections]
    assert kinds == ["gua", "gua", "gua", "gua", "xugua", "zagua"]


def test_yao_counting_with_wenyan_trap():
    """文言引文（X曰：/何谓也）不计爻题；用九用六计入。"""
    r = parse(FIXTURE)
    qian = r.sections[0]
    # 乾 fixture：初九/九二/用九 = 3（文言里的"初九曰""九四：何谓也"不算）
    assert qian.n_yao == 3
    assert r.sections[1].n_yao == 7  # 坤：6 爻 + 用六
    assert r.report.n_yao_titles == 3 + 7 + 1 + 6


def test_inline_yao_and_multi_marks_one_line():
    """蒙卦行中爻题（象曰行内"…初六：发蒙"）与同行多标记并存记账。"""
    r = parse(FIXTURE)
    meng = next(s for s in r.sections if s.gua_name == "蒙")
    assert meng.n_yao == 6  # 初六(行中)+九二+六三+六四+六五+上九
    assert meng.has_tuan and meng.has_daxiang  # 同一行里的彖与大象也记上


def test_daxiang_wide_subjects():
    """大象宽主语：君子以/上以（剥）都识别。"""
    r = parse(FIXTURE)
    bo = next(s for s in r.sections if s.gua_name == "剥")
    assert bo.has_daxiang  # "上以厚下安宅"
    assert r.report.missing_daxiang == []


def test_wenyan_attribution():
    r = parse(FIXTURE)
    wenyan = [s.gua_name for s in r.sections if s.has_wenyan]
    assert wenyan == ["乾", "坤"]


def test_gua_numbering():
    r = parse(FIXTURE)
    assert r.sections[0].display_no == "一" and r.sections[0].base_no == 1
    assert next(s for s in r.sections if s.gua_name == "剥").base_no == 23
