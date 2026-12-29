<script setup>
/**
 * 易枢 YiShu 主界面 v2（2026-12-27 用户反馈改版）：
 * ① 输入区放大（textarea 大问题框）
 * ② 手动/在线摇卦 = 选择按钮组（radio 切换，不用一个输入框混两种语义）
 * ③ 手动模式 = 日期选择器（公历）+ 初爻~上爻六格表单（少阳/少阴/老阳/老阴）
 * ④ 档案详情 = 模态弹层全文展示（含引用核验标记，阶段7）
 *
 * 免责声明（项目红线）：仅传统文化学习参考，不构成预测或决策建议。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import GuaChart from './components/GuaChart.vue'

const API = ''

/** Markdown 安全渲染：模型输出不可信 → marked 转 HTML → DOMPurify 过滤 XSS。 */
function md(text) {
  if (!text) return ''
  return DOMPurify.sanitize(marked.parse(text, { breaks: true }))
}

const tab = ref('divination')
const disclaimer = '本工具仅作传统文化学习参考，不构成任何预测或决策建议。'

/* ---------------- 断卦（SSE） ---------------- */
const question = ref('')
const castMode = ref('auto') // 'auto' 在线摇卦 | 'manual' 手动
const manualDate = ref('') // 手动模式的公历起卦日（YYYY-MM-DD）
const YAO_NAMES = ['初爻', '二爻', '三爻', '四爻', '五爻', '上爻']
const YAO_OPTIONS = [
  { value: '少阳', coin: '单', mark: '′ 静', desc: '一背·阳静' },
  { value: '少阴', coin: '拆', mark: '″ 静', desc: '二背·阴静' },
  { value: '老阳', coin: '重', mark: 'O 动', desc: '三背·阳动' },
  { value: '老阴', coin: '交', mark: 'X 动', desc: '三字·阴动' },
]
const yaos = reactive(['少阳', '少阳', '少阳', '少阳', '少阳', '少阳'])
const casting = ref(false)
const stages = reactive([])
const finalAnswer = ref('')
const citations = ref([])
const currentChart = ref(null)
const divId = ref(null)
const guardInfo = ref(null)
const totalMs = ref(null)

const STAGE_LABEL = {
  now: '取时间',
  chart: '摇卦排盘',
  evidence: '检索典籍',
  interpret: '九步推演（约 2-3 分钟）',
  verify: '引用核验',
  archive: '归档',
}
const movingCount = computed(() => yaos.filter((y) => y === '老阳' || y === '老阴').length)

async function startDivination() {
  if (!question.value.trim() || casting.value) return
  casting.value = true
  stages.length = 0
  finalAnswer.value = ''
  citations.value = []
  currentChart.value = null
  divId.value = null
  guardInfo.value = null

  const body = { question: question.value }
  if (castMode.value === 'manual') {
    if (!manualDate.value) {
      stages.push({ stage: 'error', msg: '手动排卦需选择起卦日期' })
      casting.value = false
      return
    }
    body.coins = yaos.map((y) => YAO_OPTIONS.find((o) => o.value === y).coin)
    body.date = manualDate.value // 公历起卦日（后端换算日干支与月建）
  }

  try {
    const resp = await fetch(`${API}/api/divination`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      let idx
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx)
        buf = buf.slice(idx + 2)
        const line = chunk.split('\n').find((l) => l.startsWith('data: '))
        if (!line) continue
        const ev = JSON.parse(line.slice(6))
        if (ev.stage === 'chart' && ev.chart) currentChart.value = ev.chart
        else if (ev.stage === 'done') {
          finalAnswer.value = ev.answer
          citations.value = ev.citations || []
          divId.value = ev.divination_id
          if (ev.total_ms) totalMs.value = ev.total_ms
          if (ev.guard) guardInfo.value = ev.guard
        } else if (ev.stage === 'error') {
          stages.push({ stage: 'error', msg: ev.msg })
        } else {
          stages.push(ev)
        }
      }
    }
    loadHistory()
  } catch (e) {
    stages.push({ stage: 'error', msg: String(e) })
  } finally {
    casting.value = false
  }
}

/* ---------------- 卦盘渲染 ---------------- */
/* 盘面视觉全部收敛在 GuaChart 组件（传统双列排盘样式），
   本文件只保留数据流：SSE chart 事件 → currentChart → 组件 props */

/* ---------------- 多轮对话 ---------------- */
const chatSession = ref(null)
const chatInput = ref('')
const chatSending = ref(false)
const chatLog = reactive([])

async function sendChat() {
  const msg = chatInput.value.trim()
  if (!msg || chatSending.value) return
  chatSending.value = true
  chatLog.push({ role: 'user', content: msg })
  chatInput.value = ''
  try {
    const resp = await fetch(`${API}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: chatSession.value, message: msg }),
    })
    const d = await resp.json()
    chatSession.value = d.session_id
    chatLog.push({
      role: 'assistant',
      content: d.answer,
      meta: `耗时 ${(d.total_ms / 1000).toFixed(1)}s · ${d.steps.length} 步`,
    })
  } catch (e) {
    chatLog.push({ role: 'assistant', content: `请求失败：${e}`, meta: 'error' })
  } finally {
    chatSending.value = false
  }
}

/* ---------------- 历史（模态详情） ---------------- */
const history = ref([])
const openedRecord = ref(null)

async function loadHistory() {
  try {
    const resp = await fetch(`${API}/api/history?limit=20`)
    history.value = await resp.json()
  } catch {
    /* 侧栏非关键路径 */
  }
}

async function openHistory(id) {
  const resp = await fetch(`${API}/api/history/${id}`)
  openedRecord.value = await resp.json()
}

/* ---------------- 检索 demo ---------------- */
const searchQ = ref('')
const searchMode = ref('hybrid')
const searchResults = ref([])
const searching = ref(false)

async function doSearch() {
  if (!searchQ.value.trim() || searching.value) return
  searching.value = true
  try {
    const params = new URLSearchParams({ q: searchQ.value, mode: searchMode.value, k: 5 })
    const resp = await fetch(`${API}/api/search?${params}`)
    searchResults.value = (await resp.json()).results
  } finally {
    searching.value = false
  }
}

onMounted(loadHistory)
</script>

<template>
  <div class="app">
    <header>
      <h1>易枢 · YiShu</h1>
      <p class="sub">《增删卜易》六爻研习 —— {{ disclaimer }}</p>
    </header>

    <nav>
      <button :class="{ on: tab === 'divination' }" @click="tab = 'divination'">断卦</button>
      <button :class="{ on: tab === 'chat' }" @click="tab = 'chat'">对话</button>
      <button :class="{ on: tab === 'search' }" @click="tab = 'search'">检索典籍</button>
    </nav>

    <main>
      <!-- ============ 断卦 ============ -->
      <section v-if="tab === 'divination'" class="divination">
        <textarea
          v-model="question"
          rows="3"
          class="big-q"
          placeholder="所问何事？如：近期求财趋势如何？事业有何转机？"
        ></textarea>

        <div class="mode-picker">
          <button :class="{ sel: castMode === 'auto' }" @click="castMode = 'auto'">在线摇卦</button>
          <button :class="{ sel: castMode === 'manual' }" @click="castMode = 'manual'">手动录入</button>
          <span class="mode-hint">
            {{ castMode === 'auto' ? '系统取当前时间并随机掷三枚铜钱六次' : '输入起卦日期与六爻状态（在别处实摇后录入）' }}
          </span>
        </div>

        <div v-if="castMode === 'manual'" class="manual-panel">
          <label class="date-row">
            <span>起卦日期</span>
            <input v-model="manualDate" type="date" />
          </label>
          <div class="yao-grid">
            <div v-for="(name, i) in YAO_NAMES" :key="i" class="yao-cell">
              <span class="yao-name">{{ name }}</span>
              <select v-model="yaos[i]" :title="YAO_OPTIONS.find(o => o.value === yaos[i])?.desc">
                <option v-for="o in YAO_OPTIONS" :key="o.value" :value="o.value">
                  {{ o.value }}（{{ o.desc }}）
                </option>
              </select>
              <!-- 选中回显徽标：不依赖 select 控件的显示状态，选中什么一眼可见 -->
              <span class="yao-badge" :class="{ moving: yaos[i] === '老阳' || yaos[i] === '老阴' }">
                {{ YAO_OPTIONS.find(o => o.value === yaos[i])?.mark }}
              </span>
            </div>
          </div>
          <p class="meta">动爻 {{ movingCount }} 个（老阳/老阴为动爻，变卦据此推演）</p>
        </div>

        <button class="primary big-btn" :disabled="casting" @click="startDivination">
          {{ casting ? '推演中…请耐心等待（九步推演约需 2-3 分钟）' : '起 卦 断 卦' }}
        </button>

        <p v-if="!finalAnswer && !casting && !stages.length" class="empty-hint">
          输入所问之事起卦断卦：先取时间与排盘，再检索《增删卜易》原文，
          按九步推演分步断卦并标注引用出处。整个过程约需 2~3 分钟。
        </p>

        <div v-if="stages.length" class="stages">
          <div v-for="(s, i) in stages" :key="i" class="stage" :class="{ err: s.stage === 'error' }">
            <template v-if="s.stage === 'error'">⚠ {{ s.msg }}</template>
            <template v-else>✓ {{ STAGE_LABEL[s.stage] || s.stage }} 完成<span v-if="s.ms" class="stage-ms">（{{ (s.ms / 1000).toFixed(1) }}s）</span></template>
          </div>
          <div v-if="casting" class="stage doing">… {{ STAGE_LABEL[stages[stages.length - 1]?.stage] || '处理中' }}</div>
        </div>

        <!-- 盘面：传统双列排盘（本卦|变卦，信息区+六神列+世应徽标） -->
        <GuaChart
          v-if="currentChart"
          :chart="currentChart"
          :mode-label="castMode === 'auto' ? '在线摇卦' : '手动录入'"
        />

        <article v-if="finalAnswer" class="answer">
          <h3>断卦 <span v-if="totalMs" class="stage-ms">全程 {{ Math.round(totalMs / 1000) }}s</span></h3>
          <div class="md" v-html="md(finalAnswer)"></div>
          <div v-if="guardInfo" class="guard" :class="guardInfo.verdict">
            {{ guardInfo.verdict === 'pass'
              ? `✓ 引用已核验（${guardInfo.n_verified}/${guardInfo.n_found} 条全部真实）`
              : `⚠ 引用核验：${guardInfo.n_verified}/${guardInfo.n_found} 条通过，未匹配的为复述或存疑` }}
          </div>
          <details v-if="citations.length" class="citations">
            <summary>引用出处（{{ citations.length }} 处）</summary>
            <ul>
              <li v-for="(c, i) in citations" :key="i">{{ c }}</li>
            </ul>
          </details>
          <p v-if="divId" class="meta">已归档 #{{ divId }}（见右侧占卦档案）</p>
        </article>
      </section>

      <!-- ============ 对话 ============ -->
      <section v-if="tab === 'chat'">
        <p v-if="!chatLog.length" class="empty-hint">
          与 Agent 自由对话：可连续追问，例如先"帮我排一卦问事业"，
          再"刚才那卦的世爻是什么？"——会话记忆让追问不必重摇。
        </p>
        <div class="chatlog" v-if="chatLog.length">
          <div v-for="(m, i) in chatLog" :key="i" class="msg" :class="m.role">
            <div class="content" v-html="md(m.content)"></div>
            <div v-if="m.meta" class="meta">{{ m.meta }}</div>
          </div>
        </div>
        <div class="ask row">
          <input v-model="chatInput" placeholder="输入消息，回车发送" @keydown.enter="sendChat" />
          <button class="primary" :disabled="chatSending" @click="sendChat">{{ chatSending ? '…' : '发送' }}</button>
        </div>
      </section>

      <!-- ============ 检索 ============ -->
      <section v-if="tab === 'search'">
        <div class="ask row">
          <input v-model="searchQ" placeholder="检索《增删卜易》，如：财爻持世" @keydown.enter="doSearch" />
          <select v-model="searchMode">
            <option value="hybrid">hybrid 混合</option>
            <option value="bm25">bm25 字面</option>
            <option value="vector">vector 语义</option>
            <option value="rerank">rerank 精排</option>
          </select>
          <button class="primary" :disabled="searching" @click="doSearch">{{ searching ? '…' : '检索' }}</button>
        </div>
        <p v-if="!searchResults.length && !searching" class="empty-hint">
          直接检索《增删卜易》原文片段：语义（口语化问题）/ 字面（卦名、干支等专名）/
          混合（默认兜底）三种方式，结果带书卷章节出处。
        </p>
        <div v-for="(r, i) in searchResults" :key="i" class="hit">
          <div class="cite">{{ r.citation }} · {{ r.similarity.toFixed(3) }}{{ r.is_case ? ' · 卦例' : '' }}</div>
          <div class="text">{{ r.text }}</div>
        </div>
      </section>
    </main>

    <aside>
      <h3>占卦档案</h3>
      <p v-if="!history.length" class="meta">暂无档案——在"断卦"页起一卦后自动归档</p>
      <ul>
        <li v-for="r in history" :key="r.id" @click="openHistory(r.id)">
          <b>{{ r.ben_gua }}</b> · {{ r.day_ganzhi }}日
          <span class="meta">{{ r.question.slice(0, 18) }}…</span>
        </li>
      </ul>
    </aside>

    <!-- 档案全文模态 -->
    <div v-if="openedRecord" class="modal" @click.self="openedRecord = null">
      <div class="modal-body">
        <button class="close" @click="openedRecord = null">✕ 关闭</button>
        <h3>#{{ openedRecord.id }} 【{{ openedRecord.ben_gua }}】<template v-if="openedRecord.bian_gua"> 变 【{{ openedRecord.bian_gua }}】</template></h3>
        <p class="meta">{{ openedRecord.day_ganzhi }}日 · {{ openedRecord.created_at.slice(0, 16).replace('T', ' ') }}</p>
        <p class="q">问：{{ openedRecord.question }}</p>
        <div v-if="openedRecord.citations_verified" class="guard" :class="openedRecord.citations_verified.verdict">
          {{ openedRecord.citations_verified.verdict === 'pass'
            ? `✓ 引用核验通过（${openedRecord.citations_verified.n_verified}/${openedRecord.citations_verified.n_found}）`
            : `⚠ 引用核验 ${openedRecord.citations_verified.n_verified}/${openedRecord.citations_verified.n_found} 条通过` }}
        </div>
        <!-- 盘面回放：档案里的完整 chart_json（HexagramChart.model_dump） -->
        <GuaChart v-if="openedRecord.chart" :chart="openedRecord.chart" />
        <div class="md modal-answer" v-html="md(openedRecord.answer)"></div>
        <details v-if="openedRecord.citations && openedRecord.citations.length" class="citations">
          <summary>引用出处（{{ openedRecord.citations.length }} 处）</summary>
          <ul><li v-for="(c, i) in openedRecord.citations" :key="i">{{ c }}</li></ul>
        </details>
      </div>
    </div>

    <footer>{{ disclaimer }}</footer>
  </div>
</template>

<style>
:root {
  --bg: #f6f3ec;
  --card: #fffdf8;
  --ink: #2b2620;
  --accent: #8c5a2b;
  --accent-deep: #6e4318;
  --line: #d8d0c0;
  --ok: #3a7d44;
  --warn: #b03a2e;
  /* 本应用为纯浅色主题：锁定原生控件按浅色渲染，屏蔽系统深色模式（P-014）。
     脚手架 style.css 里的 color-scheme: light dark 会把 UA 系统色 buttontext
     解析成近白色，导致未显式设 color 的按钮白字浅底隐形 */
  color-scheme: light;
}
* { box-sizing: border-box; }
body { margin: 0; font-family: 'Songti SC', 'Noto Serif SC', serif; background: var(--bg); color: var(--ink); }
.app { display: grid; grid-template-columns: 1fr 320px; grid-template-rows: auto auto 1fr auto; gap: 14px; padding: 18px; max-width: 1180px; margin: 0 auto; min-height: 100vh; }
header { grid-column: 1 / -1; }
nav { grid-column: 1 / -1; display: flex; gap: 10px; }
footer { grid-column: 1 / -1; text-align: center; font-size: 12px; opacity: 0.6; padding: 8px; }
h1 { margin: 0; font-size: 24px; letter-spacing: 6px; color: var(--accent-deep); }
.sub { margin: 6px 0 0; font-size: 13px; opacity: 0.75; }
nav button { border: 1px solid var(--line); background: var(--card); color: var(--ink); padding: 10px 26px; border-radius: 8px; cursor: pointer; font-family: inherit; font-size: 15px; letter-spacing: 2px; }
nav button.on { background: var(--accent-deep); color: #fff; border-color: var(--accent-deep); }
main { grid-column: 1; background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 22px; overflow-y: auto; min-height: 480px; }
aside { border: 1px solid var(--line); border-radius: 12px; padding: 16px; background: var(--card); }
aside h3 { margin: 0 0 10px; font-size: 15px; }
aside ul { list-style: none; margin: 0; padding: 0; }
aside li { padding: 8px 6px; border-bottom: 1px dashed var(--line); cursor: pointer; font-size: 14px; transition: background 0.15s; }
aside li:hover { background: #f0ead9; }
.meta { font-size: 12px; opacity: 0.6; }

/* ---- 断卦页改版 ---- */
.big-q { width: 100%; padding: 14px; font-size: 16px; font-family: inherit; color: var(--ink); background: #fff; border: 1px solid var(--line); border-radius: 8px; resize: vertical; min-height: 90px; line-height: 1.7; }
.mode-picker { display: flex; align-items: center; gap: 10px; margin: 14px 0; }
.mode-picker button { padding: 10px 22px; border-radius: 20px; border: 2px solid var(--line); background: var(--card); color: var(--ink); cursor: pointer; font-family: inherit; font-size: 15px; }
.mode-picker button.sel { border-color: var(--accent-deep); background: var(--accent-deep); color: #fff; }
.mode-hint { font-size: 12px; opacity: 0.65; }
.manual-panel { border: 1px solid var(--line); border-radius: 10px; padding: 16px; background: #fbf8f1; margin-bottom: 14px; }
.date-row { display: flex; align-items: center; gap: 12px; font-size: 15px; margin-bottom: 12px; }
.date-row input { padding: 8px 10px; font-size: 15px; color: var(--ink); background: #fff; border: 1px solid var(--line); border-radius: 6px; font-family: inherit; }
.yao-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; }
.yao-cell { display: flex; flex-direction: column; gap: 4px; align-items: stretch; }
.yao-name { font-size: 13px; opacity: 0.8; }
.yao-cell select {
  width: 100%;
  padding: 9px 8px;
  font-size: 14px;
  font-family: inherit;
  color: var(--ink);            /* 显式文字色——部分浏览器 select 默认色异常 */
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 6px;
  appearance: auto;             /* 恢复原生下拉箭头（被全局样式意外影响时不丢） */
}
.yao-badge {
  align-self: center;
  font-size: 12px;
  letter-spacing: 1px;
  padding: 2px 10px;
  border-radius: 10px;
  background: #ece5d5;
  color: var(--ink);
}
.yao-badge.moving { background: var(--accent-deep); color: #fff; }
.big-btn { width: 100%; padding: 15px; font-size: 18px; letter-spacing: 8px; margin-top: 4px; }
.primary { background: var(--accent); color: #fff; border: none; padding: 11px 26px; border-radius: 8px; cursor: pointer; font-family: inherit; }
.primary:disabled { opacity: 0.55; cursor: wait; }
.stages { margin: 14px 0; }
.stage { padding: 5px 10px; font-size: 14px; color: var(--ok); }
.stage-ms { font-size: 12px; opacity: 0.65; margin-left: 2px; }
.stage.doing { color: var(--accent-deep); animation: pulse 1.2s infinite; }
.stage.err { color: var(--warn); }
@keyframes pulse { 50% { opacity: 0.45; } }
/* 卦盘视觉样式已收敛到 components/GuaChart.vue（scoped），此处不再保留 */
.answer { margin-top: 18px; }
.answer h3 { font-size: 16px; margin: 0 0 10px; }
.md { font-size: 15px; line-height: 1.9; }
/* Markdown 渲染元素样式：断卦输出含 h2/h3、粗体、列表、表格、分割线 */
.md :is(h1, h2, h3, h4) { margin: 18px 0 10px; line-height: 1.4; }
.md h1 { font-size: 20px; }
.md h2 { font-size: 18px; color: var(--accent-deep); border-bottom: 1px solid var(--line); padding-bottom: 6px; }
.md h3 { font-size: 16px; color: var(--accent-deep); }
.md h4 { font-size: 15px; }
.md p { margin: 8px 0; }
.md :is(strong, b) { color: var(--accent-deep); }
.md :is(ul, ol) { padding-left: 22px; margin: 8px 0; }
.md li { margin: 4px 0; }
.md blockquote {
  margin: 10px 0; padding: 8px 14px;
  border-left: 3px solid var(--accent);
  background: #f6f1e6; border-radius: 0 6px 6px 0;
}
.md hr { border: none; border-top: 2px solid var(--line); margin: 16px 0; }
.md table { border-collapse: collapse; margin: 12px 0; width: 100%; font-size: 14px; }
.md th, .md td { border: 1px solid var(--line); padding: 7px 10px; text-align: left; }
.md th { background: #f0ead9; color: var(--accent-deep); }
.md code { background: #efe9dc; border-radius: 4px; padding: 1px 5px; font-size: 13px; }
.md pre { background: #2b2620; color: #f3ead6; padding: 12px 14px; border-radius: 8px; overflow-x: auto; }
.md pre code { background: transparent; padding: 0; }
.empty-hint {
  margin: 28px 12px;
  padding: 18px 22px;
  border: 1px dashed var(--line);
  border-radius: 10px;
  font-size: 14px;
  line-height: 1.9;
  color: var(--ink);
  opacity: 0.75;
  background: #fbf8f1;
}
.guard { margin-top: 10px; padding: 8px 12px; border-radius: 6px; font-size: 13px; }
.guard.pass { background: #e8f2e8; color: var(--ok); }
.guard.warn { background: #f9e8e4; color: var(--warn); }
.citations { margin-top: 10px; font-size: 13px; }
.citations summary { cursor: pointer; color: var(--accent-deep); }
.citations ul { margin: 6px 0 0; padding-left: 18px; opacity: 0.85; }

/* ---- 档案模态 ---- */
.modal { position: fixed; inset: 0; background: rgba(40, 34, 24, 0.55); display: flex; align-items: center; justify-content: center; z-index: 50; padding: 24px; }
.modal-body { background: var(--card); border-radius: 12px; max-width: 860px; width: 100%; max-height: 84vh; overflow-y: auto; padding: 26px 30px; position: relative; }
.modal-body h3 { margin: 0 0 6px; font-size: 18px; color: var(--accent-deep); }
.modal-body .q { font-size: 15px; margin: 10px 0; }
.close { position: absolute; top: 14px; right: 16px; border: none; background: transparent; cursor: pointer; font-size: 14px; opacity: 0.65; font-family: inherit; }
.close:hover { opacity: 1; }
.modal-answer { border-top: 1px dashed var(--line); padding-top: 12px; margin-top: 10px; }

/* ---- 其余页 ---- */
.ask { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }
.ask.row { flex-direction: row; }
.ask input, .ask select { padding: 12px; color: var(--ink); background: #fff; border: 1px solid var(--line); border-radius: 8px; font-family: inherit; font-size: 15px; flex: 1; }
.chatlog { display: flex; flex-direction: column; gap: 12px; margin-bottom: 14px; min-height: 220px; }
.hint { font-size: 14px; opacity: 0.6; }
.msg { max-width: 86%; padding: 12px 14px; border-radius: 12px; font-size: 15px; line-height: 1.8; }
.msg.user { align-self: flex-end; background: var(--accent-deep); color: #fff; }
.msg.assistant { align-self: flex-start; background: #efe9dc; border: 1px solid var(--line); }
.msg .meta { margin-top: 5px; }
.hit { border: 1px solid var(--line); border-radius: 10px; padding: 12px; margin-bottom: 10px; background: #fbf8f1; }
.hit .cite { font-size: 13px; color: var(--accent); margin-bottom: 5px; }
.hit .text { font-size: 14px; white-space: pre-wrap; }
</style>
