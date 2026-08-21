# 任务：创建 Excel 草稿模板

## 何时进入此任务

用户要求"创建 Excel 模板"、"生成补充包模板"、"先建一个空的 Excel"。

## 任务边界

- Excel 是 Agent 的可选草稿纸，用于人工浏览和整理未筛选候选，不进入月报生成流程
- 只生成空模板，不填事实；字段留空，不猜测
- 优先复制 `assets/monthly-supplement-template.xlsx`；需要预填月份或重新生成时跑 CLI

## CLI

```bash
python3 scripts/generate_monthly_report.py template \
  --month YYYY-MM \
  --output <workspace>/YYYY-MM-monthly-supplement.xlsx
```

## 模板包含的 Sheet

`metadata`、`deal_corrections`、`regulatory`、`clinical`、`capital_markets`、`policy`、`calendar`

字段定义见 `references/supplement-schema.md`。

## 填写规则（向用户说明）

- 每条关键事实必须保留 `source_name` 和 `source_url`
- 涉及监管、临床结论、交易金额和政策时，优先使用 A 级一手来源
- 无法确认的字段留空
- `deal_corrections` 只修正监控事件的金额、轮次、交易方、首付款和里程碑
- 其他 Sheet 按章节填新事实，按 `references/data-sources-by-section.md` 选择确定性来源、发现性来源或人工补充路径
- 只有同时满足严格发布资格的补充记录和交易修正进入报告
- 未批准候选只产生排除统计；已批准却不合格的记录直接 `BLOCK`

## 代码已强制的部分（agent 不用操心）

- Sheet 结构与字段校验：`_read_excel_rows` 检查缺失 Sheet 和缺失列，缺失时 `BLOCK`
- 必填字段检查：`REQUIRED_ROW_FIELDS` 定义每个 Sheet 的必填字段，缺失时 `BLOCK`
- 来源等级、证据状态、审阅状态枚举校验：`VALID_RATINGS` / `VALID_EVIDENCE` / `VALID_REVIEW`

## 发布资格

只有同时满足以下条件的记录可进入发布池（由 `generate` 任务的 `assert_model_publication_gate` 强制）：

- `review_status=approved`
- `evidence_status` 为 `primary`、`secondary` 或 `corroborated`
- 来源等级为 A 或 B
- 具有有效 HTTP(S) 原文链接

不满足时直接 `BLOCK`，不得降级为警告后继续生成。
