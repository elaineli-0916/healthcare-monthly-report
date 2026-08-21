# 医疗健康行业月报 Skill

本 Skill 读取 `monitor-healthcare-intelligence` 的月度监控数据，由 Agent 清洗、去重、挑选重要事件写入 `selection.yaml`，再生成 Markdown、可离线打开的光大 A4 HTML、统一数据包、验证报告和 QA 结果。

## 核心原则

月报的数据采集目标不是“抓尽可能多的信息”，而是建立一套满足以下要求的数据管线：

- 来源明确；
- 覆盖稳定；
- 可以追溯；
- 可以人工核验。

AI 联网搜索只用于补漏和发现候选事件，不作为主要事实来源。

最终进入月报的信息，应尽量能够回溯到：

- 官方公告；
- 临床注册记录；
- 公司公告或新闻稿；
- 交易所文件；
- 其他可信原始来源。

搜索摘要、聚合页面和 AI 回答本身不能作为月报证据。找不到直接支持关键事实的原文时，将记录保留为待核验，不得写成已确认事实。

## 整体流程

```text
数据源
  ↓
自动采集 / 新闻发现
  ↓
候选事件
  ↓
AI 分类、抽取、去重
  ↓
Agent 挑选重要事件，写入 selection.yaml
  ↓
monthly-report（只含 selection.yaml 选中的事件）
```

`selection.yaml` 是月报事实层的唯一输入：Agent 从 monitor runtime 的候选事件中挑选重要项（引用 `event_id` 并清洗字段），或直接写入监控覆盖不到的新事实。未选入 `selection.yaml` 的候选不会进入月报。Excel 只是 Agent 的可选草稿纸，不参与生成。

## 三类数据采集通道

### A. 确定性采集

用于主要覆盖，优先采用能够稳定重复执行并检查增量的数据源：

- 官方 API；
- RSS；
- 官方公告列表页。

采集时保存原始 URL、原始响应或页面、发布时间、抓取时间和内容哈希。接口成功不等于事实已经核验，关键字段仍需匹配原始记录。

### B. 发现性采集

用于发现可能遗漏的重要事件：

- `monitor-healthcare-intelligence`；
- PR Newswire；
- Google Alerts；
- AI 联网搜索。

发现结果只能进入候选事件池。必须打开原始页面、确认发布主体和关键字段后，才能进入 Excel 审核流程。

### C. 人工补充

用于自动采集不稳定或必须依靠判断的场景：

- 微信生态；
- 严重反爬网站；
- 无法自动确认的一级市场交易；
- 需要人工判断的重要事件。

人工补充同样必须填写来源名称、直接来源 URL、证据状态、审核状态和必要备注。

> 注意：这里的 A/B/C 表示“采集通道”，与 Excel 中表示证据质量的 `source_rating=A/B/C` 不是同一概念。人工补充如果引用官方原文，证据仍可为 A 级；确定性采集到的聚合内容也不一定是 A 级证据。

## 职责边界

- `monitor-healthcare-intelligence`：持续发现并分类一级市场投融资、BD、合作授权、并购和行业新闻。
- `selection.yaml`：Agent 挑选重要事件并清洗字段的唯一输入；Excel 仅为可选草稿纸。
- `healthcare-monthly-report`：读取既有数据、交叉验证、计算统计、生成报告和验证记录；默认不启动爬虫、邮件或自动发布。
- 人工审阅者：裁决关键冲突，确认独立来源，批准或拒绝候选记录。

各章节的来源、采集方式、核验原文和 Excel 去向见 [`references/data-sources-by-section.md`](references/data-sources-by-section.md)。字段定义见 [`references/supplement-schema.md`](references/supplement-schema.md)，报告口径见 [`references/report-sections.md`](references/report-sections.md)。

## 生成入口

先采集 ClinicalTrials.gov 和一个 RSS/Atom 的待审核候选：

```bash
python3 scripts/collect_monthly_sources.py \
  --month YYYY-MM \
  --output <YYYY-MM-monthly-supplement.xlsx>
```

该命令不会生成月报或自动批准记录。它只追加新候选，全部标记为 `pending_review`，并保存带内容哈希的原始响应。建议通过 `--clinical-query` 限定关注公司、资产或适应症；默认 RSS 为 EMA 新人用药品 feed，可使用 `--rss-url`、`--rss-name`、`--rss-sheet` 替换。其他章节仍由人工或 Agent 按数据源 Reference 补充。

创建月度 Excel 补充包：

```bash
python3 scripts/generate_monthly_report.py template \
  --month YYYY-MM \
  --output <workspace>/YYYY-MM-monthly-supplement.xlsx
```

读取 monitor runtime 和 `selection.yaml`，生成完整月报：

```bash
python3 scripts/generate_monthly_report.py generate \
  --month YYYY-MM \
  --runtime <monitor-runtime> \
  --selection selection.yaml
```

月报生成命令不联网。生成前应说明输入和输出目录，生成后必须检查 `qa.json` 和 `YYYY-MM-validation-report.md`；`BLOCK` 状态不得交付。正文和附录只读取严格发布池：未批准、`unverified`、C 级线索、无有效原文链接或缺关键字段的候选一律排除；已标为 `approved` 却不合格时直接阻断生成。
