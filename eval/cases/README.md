# RAG 评估集

每行一个 JSON（jsonl），字段（格式参考 lingshu 的 rag_cases.jsonl，扩展了章节定位）：

| 字段 | 必填 | 说明 |
|---|---|---|
| id | ✓ | 用例 id，报告里按它对账 |
| query | ✓ | 用户问题（口语化，贴近真实问法） |
| school | ✓ | 派别（六爻/梅花易数/…），过滤检索用 |
| expect_sections | ✓ | 期望命中的章节定位列表（book/juan/chapter/section 任一层级） |
| expect_keywords | | 期望在命中分片里出现的关键词（软校验） |
| should_refuse | | 无证据时应拒绝回答（负例） |

示例：

```json
{"id":"liuyao-caishi-001","query":"财持世在什么条件下才为吉？","school":"六爻","expect_sections":[{"book":"增删卜易","section":"求财"}],"expect_keywords":["财持世","旺相"],"should_refuse":false}
```

两条铁律：

1. **评估集是"考卷"**：改检索逻辑不能改考卷 —— 只能新增用例，不能为凑指标修改旧用例的期望值；
2. **期望值人工标注**：每条 expect_sections 必须对照原书确认，30~50 条起步，宁缺毋滥。
