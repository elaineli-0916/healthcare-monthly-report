# 任务：生成月报

## 何时进入此任务

用户要求"生成本月月报"、"跑 generate"、"出 markdown"。

## 任务边界

- 读取 monitor runtime 和已审核 Excel，不联网采集
- 不发送邮件、不自动发布
- 运行前必须告知用户：读取哪个 runtime 和 Excel、写入哪个报告目录
- 运行后必须读取 `qa.json` 并按状态决策
- 默认只生成 Markdown（供人工审阅）；需要 HTML 时显式加 `--with-html`

## 输入职责

### 监控数据（来自 monitor-healthcare-intelligence runtime）

读取顺序：

1. `intelligence/healthcare_intelligence.sqlite3` 的 `articles`、`events`、`report_runs`
2. 合并当月 `data/YYYY-MM-DD/dashboard-data.json`，补足 SQLite 中未结构化的交易事件
3. 前两者不可用时回退 `digest.txt`，QA 标记 `digest_fallback`

一级市场投融资、BD、合作授权和并购的完整清单交给监控数据维护，不要在 Excel 中复制同一份交易清单。

### selection.yaml：月报事实层的唯一输入

`selection.yaml` 决定哪些事件进入月报，以及它们被清洗后的字段。Agent 从监控候选池中清洗、去重、挑选重要事件后写这个文件。

两类条目：

1. **引用监控事件**（`event_id`）：从 SQLite 候选池挑出真实重要的交易，覆盖清洗后的公司/类型/轮次/金额/来源评级：

```yaml
selected:
  - event_id: event_439e72c5a9de5aeaaf2907cd
    company: 德睿智药
    deal_type: 投融资
    financing_round: B轮
    amount_text: 5200万美元
    currency: USD
    source_rating: B
    evidence_status: secondary
```

2. **新事实记录**（`record_type`）：监控抓不到、Agent 从官方来源采集后直接写全字段：

```yaml
  - record_type: clinical
    event_date: 2026-07-10
    company: YKY
    product_name: YKY Vaccine
    trial_id: NCT07694557
    title: A Phase 1 Study...
    source_name: ClinicalTrials.gov
    source_url: https://clinicaltrials.gov/study/NCT07694557
    source_rating: A
    evidence_status: primary
```

`record_type` 可用：`regulatory`、`clinical`、`capital_market`、`policy`、`calendar`；字段定义见 `references/supplement-schema.md`。

**Excel 不再是生成输入**。它只是 Agent 的可选草稿纸，用于人工浏览未筛选候选；`generate` 只读 SQLite 监控数据 + `selection.yaml`。

## CLI

```bash
# 默认只生成 Markdown（推荐，供人工审阅）
python3 scripts/generate_monthly_report.py generate \
  --month YYYY-MM \
  --runtime <monitor-runtime> \
  --selection selection.yaml

# 需要自包含 A4 HTML 时
python3 scripts/generate_monthly_report.py generate \
  --month YYYY-MM \
  --runtime <monitor-runtime> \
  --selection selection.yaml \
  --with-html
```

可选：

- `--output-dir <path>`：默认 `<runtime>/reports/YYYY-MM`
- `--no-llm`：禁用 LLM，分析段落标记为待补充；事实稿、表格、统计仍正常生成
- `--with-html`：同时生成自包含 A4 HTML（默认不生成）

## 输出

默认输出（不生成 HTML）：

```text
<runtime>/reports/YYYY-MM/
  YYYY-MM-monthly-supplement.xlsx
  YYYY-MM-validation-report.md
  monthly_bundle.json
  report_model.json
  healthcare_monthly_YYYY-MM.md
  qa.json
```

加 `--with-html` 时额外输出 `healthcare_monthly_YYYY-MM.html`。

生成成功且 SQLite 存在时，将 `monthly_reports` 写为 `draft`，使既有发布接口能够找到报告。生成动作本身不发布报告。

## Markdown 模板契约

Markdown 按 `assets/report_content_template.md` 的章节和表格列序生成。关键规则：

- 章节顺序：执行摘要 → 1 监管与临床 → 2 一级市场 → 3 二级市场 → 4 政策与行业动态 → 5 投资观察与日历 → 附录：数据口径与来源
- 附录必须包含"数据口径"和"来源索引"两节
- **事实表每行的来源列必须是可点击 HTTP(S) 链接**；缺失时 `md_source()` 直接 `BLOCK`，不填"—"
- 行业新闻条目也必须带来源链接
- 来源索引列出所有唯一来源（名称 + URL + 等级标记）

## 代码已强制的部分（agent 不用操心，不要在 prompt 中重复）

以下规则由 `monthly_report.py` 强制执行，违反时直接 `BLOCK`：

| 规则 | 强制位置 |
|---|---|
| 未 `approved` / `unverified` / C 级 / 无有效 HTTP(S) 链接 / 缺关键字段 → `BLOCK` | `assert_model_publication_gate` |
| **事实表来源列必须渲染出可点击 HTTP(S) 链接，缺失直接 `BLOCK`** | `md_source` |
| 跨源去重（URL 或 日期+标题 指纹） | `dedupe_records` |
| 事件日期 vs 发布日期区分；缺失日期显示 `—` 并置后 | `_fact_date` / `_sort_fact_records` |
| 事实表按日期升序、缺失日期置后、稳定排序 | `_sort_fact_records` |
| 金额单位换算、按币种分别汇总 | `extract_amount` / `_amounts_by_currency` |
| 分类小计 = 总事件数；金额披露率分子只含明确金额 | `compute_stats` |
| QA 状态自动计算（PASS / WARN / BLOCK） | `finalize_qa` |
| LLM 上下文只送 `monthly_bundle.json` 内事实 | `_compact_llm_context` |
| LLM 失败自动降级为占位分析 | `default_analysis` |
| 表格列序、章节顺序、来源链接渲染 | `render_markdown` |
| 每份报告包含"仅供信息研究，不构成投资建议" | `render_markdown` |
| Sheet 结构与必填字段校验 | `_read_excel_rows` / `REQUIRED_ROW_FIELDS` |
| 来源等级、证据状态、审阅状态枚举校验 | `VALID_RATINGS` / `VALID_EVIDENCE` / `VALID_REVIEW` |
| Markdown 章节契约校验 | `validate_markdown_outputs` |

HTML 生成时额外强制（`--with-html`）：

| 规则 | 强制位置 |
|---|---|
| HTML 模板 SHA-256 校验、10 页结构、14 张表 | `render_html` / `validate_html_outputs` |
| 演示数据残留、已废弃版面标记（`guangda-1`/`--navy`/`report-shell`/`sector-chart`）→ `BLOCK` | `render_html` |
| HTML 正文与附录记录覆盖 = 报告模型记录数 | `validate_html_outputs` |
| HTML 自包含（无外部脚本/样式/图片） | `validate_html_outputs` |

## agent 必须理解的写作口径决策表

LLM 生成 6 段分析时（executive_summary、regulatory_clinical_observation、deal_observation、capital_market_observation、policy_observation、investment_observations），agent 必须按以下口径判断事实性质。代码不强制这些口径——这是写作质量门槛，靠 prompt 保证。这些决策表已内嵌在 `ANALYSIS_SYSTEM_PROMPT` 常量中，LLM 调用时会自动收到。

### 监管动作口径

| 监管阶段 | 写作口径 | 禁用表述 |
|---|---|---|
| 申报 | "已申报"，标注"未获批" | "获批" |
| 受理 | "获受理"，标注"未获批" | "获批" |
| 优先审评 | "纳入优先审评"，标注"未获批" | "获批" |
| 批准 | "获批" | — |
| 附条件批准 | "附条件获批"，注明条件 | "获批"（不带条件） |
| 撤回 | "撤回" | "拒绝" |
| 拒绝 | "未获批"或"被拒绝" | "撤回" |

### 临床试验口径

| 试验状态 | 写作口径 | 禁用表述 |
|---|---|---|
| 注册 / 开始招募 | "已注册" / "开始招募" | "阳性"、"达到终点"、"获批" |
| 招募中 | "招募中" | "阳性" |
| 数据读出 | "披露数据"（注明具体数值） | "阳性"（无数据支持时） |
| 达到主要终点 | "达到主要终点"（注明数值） | — |
| 未达到主要终点 | "未达到主要终点" | "失败"（无下游判断时） |

### 金额口径

| 金额表述 | 写作口径 | 禁用表述 |
|---|---|---|
| "最高可达" / "潜在" | "潜在最高 X" | "已支付 X"、"融资 X" |
| "超过" / "逾" | "超过 X" | "X"（不带方向） |
| "约" / "近" | "约 X" | "X"（不带近似） |
| 首付款 + 里程碑 | 分别表述："首付款 X，里程碑潜在 Y" | "交易总额 X" |
| 估值 | "估值 X" | "融资 X" |
| 未披露 | "金额未披露" | 任意具体数字 |

按原币种分别汇总；没有明确汇率、换算日期和方法时不得跨币种合计或排序。估值不得计入融资额；潜在最高交易额不得写成已支付金额。

### 政策口径

| 政策阶段 | 写作口径 | 禁用表述 |
|---|---|---|
| 征求意见 | "发布征求意见稿" | "发布"、"出台" |
| 形式审查 | "进入形式审查" | "获批" |
| 正式发布 | "正式发布" | — |
| 生效 | "正式生效" | "发布"（混用） |
| 试行 / 试点 | "试点" / "试行"，注明范围 | "全面实施" |

### 资本市场口径

| 数据状态 | 写作口径 | 禁用表述 |
|---|---|---|
| 完整行情序列 | 计算并展示月涨跌幅 | — |
| 缺完整行情 | "本月行情未接入" | 任意具体涨跌幅 |
| 申报 / 发行中 | "已申报" / "已发行"（注明状态） | "上市"（未上市时） |
| 复权方式 | 注明前复权 / 后复权 | 不注明复权方式 |

### 跨语言与跨主体识别

- 公司中英文名称必须归一到同一主体
- 简称、品牌名和母子公司关系需识别后判断是否同一事件
- 同一公司、日期和金额仅因币种换算或中英文表述不同，不得计为两起交易
- 同一事件只保留一条主记录，优先级为 A 级原文 > B 级原始发布 > B 级转载 > C 级线索

## LLM 分析的约束

`generate_analysis()` 调用 LLM 生成 6 段分析。约束：

- 只依据 `monthly_bundle.json` 内事实，不得补充外部事实或猜测缺失字段
- 每项判断尽量标注支持它的 `record_id`
- `investment_observations` 是 3-5 个对象，每个对象包含 `title`、`conclusion`、`next_month`
- 中文写作，审慎、简洁、数据锚定
- LLM 不可用时保留完整事实稿，不中断生成
- 不自动标记 `corroborated`；只有人工确认独立来源后才允许使用
- 合并事件时保留所有贡献来源和原始输入位置

## QA 门槛与交付决策

生成后必须读取 `qa.json`：

| 状态 | 决策 | agent 行为 |
|---|---|---|
| `PASS` | 可进入人工内容审阅 | 把 markdown 路径给用户，列出关键统计 |
| `WARN` | 仍可审阅，但必须处理或接受列出的数据缺口 | 把警告清单给用户，让用户决定是否继续；必须在验证报告和正文披露限制 |
| `BLOCK` | 不得交付 | 列出 errors，建议修正方向（月份、Excel 结构、监控数据或渲染错误），重新生成 |

`qa.json.metrics.publication_gate` 必须保存发布资格预检汇总；任何正文或附录记录都必须来自其中的 `published` 集合。

## 重点检查项（agent 必须主动报告）

- 监控数据覆盖天数和缺失日期
- 未匹配或多义的 `deal_corrections`
- 交易金额披露率和临床试验编号覆盖率
- 来源 URL、证据状态和审阅状态
- 去重指纹、独立来源判断、字段冲突和金额性质
- `YYYY-MM-validation-report.md` 是否完成关键计算回算和限制说明
- Markdown 与 HTML 章节完整性
- HTML 是否包含外部脚本、样式或图片依赖

人工审阅时不得把 `pending_review` 或 `unverified` 写成已确认事实。发布前核对所有关键统计、来源链接和 LLM 分析。

正文与附录是同一个发布池的两种呈现位置。附录不是待审核区、原始抓取转储区或脏数据兜底区。

## 交叉验证工作流（agent 理解用，不操作）

以下 6 步在 `build_bundle` 中由代码执行，agent 不需要操作，但需要理解每一步在做什么，以便向用户解释 QA 报告。

| 步骤 | 做什么 | 代码位置 |
|---|---|---|
| 1. 分级并定位原始来源 | A/B/C 分级，多个转载只算一个来源 | `publication_issues` |
| 2. 按事件类型核对字段 | 通用字段 + 监管/临床/交易/政策/资本市场各自字段 | `publication_issues` / `REQUIRED_ROW_FIELDS` |
| 3. 跨源去重并处理冲突 | 指纹为"公司或申办方 + 资产或产品 + 事件日期 + 事件类型 + 金额"，冲突时保留多个值不静默覆盖 | `dedupe_records` |
| 4. 规范金额与统计口径 | 区分融资额/估值/首付款/里程碑/潜在最高，按原币种分别汇总 | `extract_amount` / `compute_stats` |
| 5. 验证报告模型和成品 | 发布资格预检、HTML 模板契约、章节完整性 | `assert_model_publication_gate` / `render_html` |
| 6. 保存完整审计记录并确定状态 | 每月保存 `YYYY-MM-validation-report.md`，QA 状态由 errors/warnings 自动计算 | `finalize_qa` |

每月生成 `YYYY-MM-validation-report.md`，至少包含：范围与日期、方法、去重与冲突处理、关键计算回算、来源与链接检查、呈现检查和剩余限制。
