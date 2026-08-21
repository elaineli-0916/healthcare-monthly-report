# 任务：采集补充候选

## 何时进入此任务

用户要求"采集本月候选"、"拉 ClinicalTrials"、"补 EMA feed"、"先把候选池建起来"。

## 任务边界

- 只追加稳定 ID 未出现过的新行，不修改已有行
- 所有新行统一为 `pending_review`，人工必须打开原文核验后才可改为 `approved`
- 候选池永远不进入正文或附录；正文/附录的发布门槛由 `generate` 任务保证
- 采集结束必须停在候选池，不生成月报、不发送邮件、不自动批准

## CLI

```bash
python3 scripts/collect_monthly_sources.py \
  --month YYYY-MM \
  --output <YYYY-MM-monthly-supplement.xlsx>
```

参数：

- `--clinical-query <公司、资产或适应症>`：限定 ClinicalTrials.gov 范围；不提供时最多读取 200 条宽口径候选，仍有后续页时摘要标 `WARN`
- `--rss-url` / `--rss-name` / `--rss-sheet` / `--rss-rating`：替换默认 EMA 新人用药品 feed
- `--skip-rss` / `--skip-clinicaltrials`：只采其中一个来源

## 运行前必须告知用户

- 会访问哪些来源
- 写入哪个 Excel 和原始响应目录
- 明确不会生成月报、发送邮件或自动批准候选

## 运行后必须报告

- 每个来源新增了多少条候选
- 是否被上限截断
- 是否有来源失败
- 提醒用户：候选默认 `pending_review`，必须打开原文核验后才可改为 `approved`

## 当前自动支持的来源

- ClinicalTrials.gov API v2：本月首次发布、在中国有试验地点、产业申办的干预性试验 → `clinical` Sheet
- 标准 RSS/Atom：默认 EMA 新人用药品 feed → `regulatory` Sheet

其他章节（监管非 EMA、交易、政策、资本市场、日历）继续按 `references/data-sources-by-section.md` 由人工或 Agent 整理进 Excel。AI 搜索只用于发现和寻找原文，不得直接批准记录。

## 原始响应与摘要

采集器保存带 SHA-256 内容哈希的 `YYYY-MM-source-raw/` 原始响应和 `YYYY-MM-collection-summary.json`。

来源成功但当月为 0 条、采集被上限截断或任一来源失败时均标记 `WARN`。

RSS 发布日期只作为候选日期；ClinicalTrials.gov 首次发布日期只代表注册记录发布。人工必须打开原文核验后才可改为 `approved`。

## 候选记录的字段要求

每条候选必须包含：

- 直接来源 URL（HTTP/HTTPS）
- 来源名称
- 来源等级（A/B/C，见下表）
- 证据状态（默认 `unverified`）
- 审阅状态（默认 `pending_review`）
- 事件日期、标题、主体

## 来源等级判定

| 等级 | 含义 | 示例 |
|---|---|---|
| A | 监管机构、政府部门、ClinicalTrials.gov、交易所、SEC、公司官网、正式投资者公告 | FDA 批准信、ClinicalTrials.gov 注册记录、港交所公告 |
| B | PR Newswire、Business Wire、可信行业媒体、公司认证公众号、可追溯到发布主体的转载 | Endpoints News、Fierce Biotech、公司公众号 |
| C | 聚合页、自媒体、搜索摘要、来源不明确内容 | 只能作为检索线索，不得作为最终来源 |

来源数量多不等于证据独立。多个转载、同一新闻稿的多渠道分发、同一聚合平台的不同页面只算一个来源。只有两个以上真正独立、且直接支持同一字段的来源，才允许标记 `corroborated`。

写作口径决策：

- 只有 A 级原文可确认关键事实
- 只有 B 级来源时可保留，但必须标记 `secondary` 并进入 `WARN`
- C 级线索只能作为检索线索，不得作为最终来源
