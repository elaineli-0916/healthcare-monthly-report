# 月报 Excel 补充数据包字段规范

## 目录

- 通用规则
- metadata
- deal_corrections
- regulatory
- clinical
- capital_markets
- policy
- calendar
- 来源与证据

## 通用规则

- 使用 `YYYY-MM-DD` 日期。
- 金额文字保留原文；结构化金额统一填写“百万”单位。
- `amount_value_mn=200` 表示 200 百万对应币种，不表示 200 元。
- 缺失字段留空，不填写“猜测”“可能”或模型推断值。
- `source_url` 填直接支持该记录的页面，而不是搜索结果页。
- `review_status` 推荐填写 `approved`；未完成核验时填写 `pending_review`。只有 `approved` 记录进入最终报告。

公共溯源字段：

| 字段 | 说明 |
|---|---|
| `source_name` | 发布机构或原始来源名称 |
| `source_url` | 直接来源 URL |
| `source_rating` | `A` / `B` / `C` |
| `evidence_status` | `primary` / `secondary` / `corroborated` / `unverified` |
| `review_status` | `approved` / `pending_review` / `draft` / `rejected` |
| `notes` | 口径、不确定性或人工备注 |

## metadata

使用纵向键值结构：

| key | value | description |
|---|---|---|
| `report_month` | `2026-08` | 必须与生成命令一致 |
| `data_as_of` | `2026-08-31` | 数据截止日 |
| `author` | 团队或作者 | 展示于封面 |
| `scope_notes` | 数据范围说明 | 记录异常口径 |

## deal_corrections

只修正监控管线已发现的一级市场、BD、合作授权或并购事件，不新增完整交易清单。

### 匹配字段

按以下顺序匹配：

1. `match_event_id`：SQLite `events.id`，最可靠；
2. `match_source_url`：监控记录中的原始来源 URL；
3. `event_date` + `company` + `deal_type`：必须唯一命中。

匹配 0 条或多条时不覆盖，并在 `qa.json` 记录警告。

### 修正字段

| 字段 | 说明 |
|---|---|
| `company` | 主要公司正式名称 |
| `deal_type` | 投融资、合作授权、并购等 |
| `financing_round` | 天使轮、A 轮、战略融资等 |
| `amount_text` | 原文金额，如“2 亿元人民币” |
| `amount_value_mn` | 结构化总金额，百万单位 |
| `currency` | `CNY` / `USD` / `HKD` / `EUR` 等 |
| `investors` | 投资机构，多个用中文顿号分隔 |
| `counterparties` | BD 或并购交易方 |
| `asset` | 涉及产品、管线或资产 |
| `upfront_value_mn` | 首付款，百万单位 |
| `milestone_value_mn` | 里程碑金额，百万单位 |

## regulatory

建议来源：CDE、NMPA、FDA、EMA 或其他监管机构官网。

| 字段 | 说明 |
|---|---|
| `record_id` | 可选外部稳定 ID；留空时自动生成 |
| `event_date` | 本月监管事件日期 |
| `company` | 申请人或持有人 |
| `product_name` | 药品或器械通用名/正式名 |
| `indication` | 适应症或用途 |
| `regulator` | CDE / NMPA / FDA / EMA 等 |
| `region` | 中国、美国、欧盟等 |
| `application_type` | IND / NDA / BLA / 器械注册等 |
| `decision` | 受理、获批、拒绝、撤回等 |
| `effective_date` | 决定生效日期 |
| `title` | 可独立阅读的事件标题 |
| `level_1_category` | 监控分类一级赛道 |
| `level_2_category` | 监控分类二级赛道 |

## clinical

建议来源：ClinicalTrials.gov、其他官方试验注册库、论文原文或公司正式数据公告。

| 字段 | 说明 |
|---|---|
| `event_date` | 本月状态变更或数据披露日期 |
| `company` | 主要公司 |
| `sponsor` | 试验申办方 |
| `product_name` | 资产或产品名称 |
| `target` | 靶点或作用机制 |
| `indication` | 适应症 |
| `trial_id` | NCT、CTR 等注册编号 |
| `clinical_phase` | I / II / III 期等 |
| `recruitment_status` | 招募状态 |
| `enrollment` | 计划或实际入组数 |
| `primary_endpoint` | 主要终点 |
| `data_highlight` | 已披露关键结果；没有结果时留空 |
| `title` | 可独立阅读的事件标题 |

不要把“试验注册”写成“取得阳性结果”。`data_highlight` 必须能由来源直接支持。

## capital_markets

行情可由 AkShare/东方财富导出，IPO、再融资和重组使用交易所或公司公告核验。

| 字段 | 说明 |
|---|---|
| `event_date` | 行情截止日或资本事件日期 |
| `company` | 公司名称 |
| `ticker` | 股票代码 |
| `market` | A 股、港股、美股等 |
| `event_type` | IPO、再融资、重组、行情等 |
| `progress` | 受理、问询、上市、董事会预案等 |
| `monthly_return_pct` | 月涨跌幅百分数，填写 `3.2` 表示 3.2% |
| `benchmark_return_pct` | 同期基准涨跌幅百分数 |
| `amount_text` | 融资金额原文 |
| `amount_value_mn` | 结构化金额，百万单位 |
| `currency` | 币种 |
| `title` | 事件标题 |

涨跌幅是以零为真实中心的有方向变量。报告必须同时显示正负号和数值，不能只用颜色表达。

## policy

建议来源：CDE、NMPA、国家医保局、国家卫健委及其他政府官网。

| 字段 | 说明 |
|---|---|
| `event_date` | 政策发布日期 |
| `issuer` | 发布机构 |
| `title` | 政策正式标题 |
| `effective_date` | 生效日期 |
| `scope` | 适用对象或范围 |
| `impact_summary` | 基于政策原文的简短影响摘要 |

政策影响若属于分析判断，应保持审慎并标注为分析，不得伪装成政策原文结论。

## calendar

记录报告月份之后一个自然月的预期催化：

| 字段 | 说明 |
|---|---|
| `expected_date` | 预计发生日期 |
| `event_type` | 临床、监管、会议、财报、资本市场等 |
| `company` | 公司名称 |
| `asset` | 产品或资产 |
| `catalyst` | 预计催化内容 |
| `title` | 日历事件标题 |

日期不确定时可使用预计窗口的首日，并在 `notes` 说明范围。

## 来源与证据

- A 级：监管机构、政府、交易所、公司官方、试验注册库、论文原文。
- B 级：专业数据库、成熟行业媒体、主流财经媒体。
- C 级：聚合、转载、自媒体或来源不明确内容，仅作线索。
- `primary`：事件第一手发布方。
- `secondary`：报道或转载另一方消息。
- `corroborated`：人工确认两个以上真正独立来源相互印证。
- `unverified`：无法核实。

智慧芽、ByDrug 或微信公众号聚合可用于发现交易线索；金额、监管、临床结论和政策含义必须回到一手来源核验，无法核验时保留 `unverified`。
