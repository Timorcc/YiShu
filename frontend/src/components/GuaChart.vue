<script setup>
/**
 * 传统排盘样式组件（2026-12-28 用户参照传统排盘软件截图定稿）：
 *   信息区（日干支/月建/旬空/属宫）+ 标题行 + 双列卦象（本卦 | 变卦）。
 * 行结构：[六神][六亲+纳甲干支+五行][爻条][世应] [变卦同构]，上爻在顶。
 * 爻条纯 CSS：阳=整条、阴=两段；动爻爻条红色（老阳=红整条 O、老阴=红两段 X），
 *   变卦列动爻行文字同色高亮——两列并排对比即知何爻动、动出什么。
 * 变卦列世应不显示：数据契约只存本卦世应（断卦以本卦为据，原书口径），
 *   前端不重复实现八宫推世应的领域逻辑（需要时在 core/divination 扩展）。
 *
 * props.chart = HexagramChart.model_dump()（lines 初爻在前，见 core/divination/liuyao/models.py）
 */
import { computed } from 'vue'

const props = defineProps({
  chart: { type: Object, required: true },
  modeLabel: { type: String, default: '' }, // 起卦方式（档案里无此数据则不显示该行）
})

const isYang = (coin) => coin === '单' || coin === '重'
const isMoving = (coin) => coin === '重' || coin === '交'

/* 行数据一次算齐（上爻在顶、初爻在底，与传统排盘一致）。
   字段兜底链 ganzhi→branch：早期归档（如档案 #1）chart_json 是旧结构、
   无纳甲干支字段，退回显示地支，避免拼出 "undefined" */
const rows = computed(() =>
  [...props.chart.lines].reverse().map((ln) => {
    const moving = isMoving(ln.coin)
    const benText = `${ln.relative}${ln.ganzhi ?? ln.branch ?? ''}${ln.element}`
    /* 伏神显示文本（飞伏神章第二十八）：本卦缺亲从宫首卦同爻位借，
       小字标在飞神六亲上方；旧档案无 fu_* 字段 → 空串不渲染 */
    const fu = ln.fu_relative
      ? `${ln.fu_relative}${ln.fu_ganzhi ?? ln.fu_branch ?? ''}${ln.fu_element ?? ''}`
      : ''
    return {
      position: ln.position,
      spirit: ln.spirit || '',
      fu,
      benText,
      benYang: isYang(ln.coin),
      moving,
      /* 原书爻符（Coin 语义：重=三背老阳 O 动、交=三字老阴 X 动）——
         动爻在爻条旁标 O/X，静爻不标（原书口径只标动爻） */
      mark: ln.coin === '重' ? 'O' : ln.coin === '交' ? 'X' : '',
      shi: ln.is_shi,
      ying: ln.is_ying,
      /* 变卦列：动爻→变出之爻（阴阳翻转；六亲按本宫论，原书口径），非动爻→同本卦 */
      bianText: moving
        ? `${ln.bian_relative ?? ''}${ln.bian_ganzhi ?? ln.bian_branch ?? ''}${ln.bian_element ?? ''}`
        : benText,
      bianYang: moving ? !isYang(ln.coin) : isYang(ln.coin),
    }
  }),
)
</script>

<template>
  <div class="guap" :class="{ 'has-bian': !!chart.bian_gua }">
    <!-- 信息区：标签加粗 + 冒号 + 内容，与截图同构 -->
    <div class="info">
      <p v-if="modeLabel"><b>起卦方式</b>：{{ modeLabel }}</p>
      <p v-if="chart.day_ganzhi"><b>日干支</b>：{{ chart.day_ganzhi }}日</p>
      <p v-if="chart.month"><b>月建</b>：{{ chart.month }}</p>
      <p v-if="chart.xun_void && chart.xun_void.length"><b>旬空</b>：{{ chart.xun_void.join('') }}</p>
      <p v-if="chart.palace"><b>属宫</b>：{{ chart.palace }}（{{ chart.palace_element }}）</p>
    </div>

    <!-- 标题行：与本卦/变卦各列严格对齐（同一 grid；mark 列为空占位） -->
    <div class="grid-row head">
      <span class="spirit-col">六神</span>
      <span class="gua-title">本卦：{{ chart.ben_gua }}</span>
      <span></span>
      <span></span>
      <span></span>
      <template v-if="chart.bian_gua">
        <span></span>
        <span class="gua-title">变卦：{{ chart.bian_gua }}</span>
        <span></span>
      </template>
    </div>

    <!-- 六爻行：上爻 → 初爻 -->
    <div v-for="ln in rows" :key="ln.position" class="grid-row line">
      <span class="spirit-col">{{ ln.spirit }}</span>
      <span class="liuqin-stack">
        <span v-if="ln.fu" class="fu">{{ ln.fu }}</span>
        <span class="liuqin">{{ ln.benText }}</span>
      </span>
      <span class="bars" :class="{ moving: ln.moving }">
        <i v-if="ln.benYang"></i>
        <template v-else><i></i><i></i></template>
      </span>
      <!-- mark 列必须恒渲染占格（v-if 会让非动爻行少一个子元素，
           Grid 按 DOM 顺序填列 → 整行左移一列错位，P-017） -->
      <span class="yao-mark">{{ ln.mark }}</span>
      <span class="sy-col">
        <span v-if="ln.shi" class="sy shi">世</span>
        <span v-else-if="ln.ying" class="sy ying">应</span>
      </span>
      <template v-if="chart.bian_gua">
        <span class="col-gap"></span>
        <span class="liuqin" :class="{ changed: ln.moving }">{{ ln.bianText }}</span>
        <span class="bars" :class="{ moving: ln.moving }">
          <i v-if="ln.bianYang"></i>
          <template v-else><i></i><i></i></template>
        </span>
      </template>
    </div>
  </div>
</template>

<style scoped>
/* 根容器：卡片式（断卦页/档案弹层通用） */
.guap {
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #fbf8f1;
  padding: 16px 20px 18px;
  margin: 14px 0;
}

/* 信息区：标签加粗、内容常规 */
.info { display: grid; gap: 3px; font-size: 14px; margin-bottom: 14px; }
.info b { font-weight: 700; }

/* 行 grid：[六神 3.2em][六亲 max-content][爻条 108px][世应 2.6em]
   有变卦时追加：[间隙 18px][变卦六亲][变卦爻条]——列宽由内容最大值决定，两列天然对齐 */
.grid-row {
  display: grid;
  grid-template-columns: 3.2em minmax(7.5em, max-content) 108px 1.1em 2.6em;
  column-gap: 14px;
  align-items: center;
}
.has-bian .grid-row {
  grid-template-columns: 3.2em minmax(7.5em, max-content) 108px 1.1em 2.6em 18px minmax(7.5em, max-content) 108px;
}

.head { margin-bottom: 6px; padding-bottom: 6px; border-bottom: 1px solid var(--line); }
.gua-title { font-weight: 700; color: var(--accent-deep); font-size: 15px; }
.col-gap {}

.spirit-col { font-size: 13px; color: var(--accent-deep); }
.liuqin-stack { display: flex; flex-direction: column; justify-content: center; }
/* 伏神：小字 + 暖棕，标在飞神六亲上方（传统排盘惯例） */
.fu { font-size: 12px; line-height: 1.3; color: var(--accent); }
.liuqin { font-size: 15px; white-space: nowrap; }
.liuqin.changed { color: var(--warn); font-weight: 700; }
.line { padding: 5px 0; }

/* 爻条：阳=一个 <i> 撑满，阴=两个 <i>（47px + 14px 缝 + 47px = 108px）。
   动爻变红：老阳=红整条、老阴=红两段，一眼可辨 */
.bars { display: flex; gap: 14px; height: 12px; width: 108px; }
.bars i { background: #c07840; border-radius: 2px; flex: 1; }
.bars i + i { flex: 0 0 47px; }
.bars.moving i { background: var(--warn); }
/* 动爻 O/X 标记（原书爻符：重=老阳O、交=老阴X）——与动爻条同色 */
.yao-mark { font-size: 14px; font-weight: 700; color: var(--warn); line-height: 1; }

/* 世应徽标：世=实底、应=描边 */
.sy-col { text-align: left; }
.sy { font-size: 12px; line-height: 1; padding: 3px 8px; border-radius: 10px; }
.sy.shi { background: var(--accent-deep); color: #fff; }
.sy.ying { border: 1px solid var(--accent-deep); color: var(--accent-deep); }
</style>
