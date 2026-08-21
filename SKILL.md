---
name: healthcare-monthly-report
description: 基于 monitor-healthcare-intelligence 已抓取的医疗行业日报数据和人工或 Agent 整理的标准化 Excel 补充包，交叉验证来源、字段、重复事件和统计口径，生成可追溯的医疗健康行业月报，同时输出 Markdown、自包含 A4 HTML、统一月度数据包、报告模型、月度数据验证报告和 QA 结果。生成的 HTML 支持无后端的临时原位编辑，并将当前页面导出为 Markdown、Word 或 PDF。复用监控管线的一级市场投融资、BD、并购采集与分类能力，并补充监管、临床、二级市场、政策和下月日历。当用户要求生成、更新、校验或排查医疗月报、投研月报、行业月度报告、月度投资观察、月报 Excel 补充模板、数据交叉验证或 Markdown/HTML/Word/PDF 月报时使用。
---

# 生成医疗健康行业月报

以 `monthly_bundle.json` 作为唯一事实数据层，从同一个 `report_model.json` 渲染 Markdown 和 HTML。不得从 Markdown 反向推断 HTML 内容，不得让 LLM 补猜缺失事实。

## 任务路由

用户通常会自然地这样说。每句话背后都是一条完整链路，不是单条命令：

### 生成月报内容

"生成 8 月医疗健康行业月报"、"生成 8 月上旬创新药赛道信息"、"出 8 月月报"

链路：读当月日报 → 通过 monitor DB MCP（`healthcare-intelligence`）检索并验证事实与原文链接 → 清洗、去重、交叉验证 → 补充网络核验 → 按 `report_content_template.md` 写 Markdown 初稿 → 留给人工审批。

子文档：`references/workflow-generation.md`；数据不足时补采集，另读 `references/workflow-collection.md`。

### 采集候选数据

"采集本月候选"、"拉 ClinicalTrials 数据"、"补 EMA feed"

链路：采集候选 → 全部标 `pending_review` → 停在人工审核，不直接生成月报。

子文档：`references/workflow-collection.md`。

### 转成 Markdown 或专业排版

"把内容转成 Markdown"、"转成专业风格排版"、"要 HTML"、"导出 Word / PDF"

链路：从已核实的 `monthly_bundle.json` / `report_model.json` 渲染 Markdown；定稿后渲染光大 A4 HTML，需要时从 HTML 导出 Word / PDF。

子文档：`references/workflow-generation.md`；涉及排版与导出，另读 `references/workflow-html-contract.md`。

### 查询字段、口径与来源

"查字段"、"看章节口径"、"按章节找来源"

链路：只读 `references/` 中对应文档，不生成内容、不采集、不改数据。

月报事实层由 `selection.yaml` 唯一决定：Agent 从监控候选池中清洗、去重、挑选重要事件，把结果写入 `selection.yaml`（引用 `event_id` 的监控事件 + 直接写全字段的新事实），`generate` 只读取这个选择文件。Excel 只是 Agent 的可选草稿纸，不进入生成流程。候选记录不得直接进入正文或附录。

**生成前的 DB 一致性校验（只能经由 MCP）**：Agent 对上游数据的所有读取都通过 `healthcare-intelligence` MCP 工具（`search_medical_news` / `get_record` / `get_daily_dashboard`），不得直接用 sqlite3 连接数据库。从日报提取关键事件时，必须用 `get_record` 按 `event_id` 或 `canonical_url` 逐条核对标题、事件日期、金额和来源链接，确认日报与 MCP 返回数据一致后才能写入报告。日报与 MCP 返回数据不一致、或 MCP 找不到对应记录时，该事件必须标记"待核验"，不得凭日报内容自造事实或链接。

## 全局不变式

无论进入哪个任务，以下规则始终成立：

1. **事实数据层**：`monthly_bundle.json` 是唯一事实数据层；Markdown 和 HTML 都从 `report_model.json` 渲染；不得从 Markdown 反向推断 HTML
2. **候选 vs 发布**：监控候选池永远不进入正文或附录；只有 `selection.yaml` 明确选中的事件才发布，发布资格由 `generate` 任务的 `assert_model_publication_gate` 强制
3. **不联网生成**：`generate` 命令不联网；联网只发生在 `collect_monthly_sources.py`
4. **不自动批准**：AI 搜索只用于发现候选，不得直接批准记录；批准只能由人工完成
5. **不绕过 BLOCK**：QA 状态为 `BLOCK` 时不得交付；`WARN` 时必须把警告清单交给用户决定
6. **默认只生成 Markdown**：`generate` 默认只输出 Markdown 供人工审阅；需要 HTML 时显式加 `--with-html`
7. **事实表强制原文链接**：每条事实表行的来源列必须是可点击 HTTP(S) 链接；缺失时 `md_source()` 直接 `BLOCK`，不填"—"
8. **不修改模板原件**：HTML 模板原件锁定为只读，除非用户再次明确授权
9. **不假设工作流**：当前架构下 HTML 修改只在浏览器会话内有效，不会回写 `report_model.json` 或 `monthly_bundle.json`；如需把人工修改同步回数据层，请让 Agent 重新生成报告

10. **严禁手写或虚构链接**：来源链接必须程序化取自 `healthcare-intelligence` MCP 返回的 `canonical_url` 或日报原文，严禁手写、截断、拼凑、使用占位符或凭记忆构造。任何事件在进入 `selection.yaml` 或报告前，必须用 MCP 返回的 `canonical_url` 验证链接一致性；MCP 中不存在该链接或事件时，标记"待核验"，不得伪造可点击链接。

## 子文档加载规则

- 进入任务前先读对应子文档
- 不要预加载所有子文档
- 子文档之间的引用通过相对路径
- 已有 references（`data-sources-by-section.md`、`supplement-schema.md`、`report-sections.md`）继续作为字段、口径、来源的权威定义
- 代码已强制的规则在子文档中以"代码已强制的部分"小节列出，agent 不需要在 prompt 中重复这些规则

## Code structure

```text
healthcare-monthly-report/
├── SKILL.md                                      # 路由层（本文件）
├── README.md                                     # 面向使用者的数据原则、采集流程、职责边界与运行入口
├── agents/
│   └── openai.yaml                               # Skill 列表名称、简介与默认提示词
├── scripts/
│   ├── generate_monthly_report.py                # 月报主 CLI：生成补充包或完整月报
│   ├── collect_monthly_sources.py                # ClinicalTrials.gov 与 RSS/Atom 的待审核候选采集 CLI
│   ├── monthly_report.py                         # 核心实现：读取、归一化、交叉验证、统计、QA 与渲染
│   ├── create_supplement_template.py             # 生成标准化 Excel 补充包的兼容 CLI
│   ├── fill_monthly_md.py                        # 后端 POST /api/reports/monthly/generate 调用的旧路径适配器；Agent 不直接使用
│   ├── md_to_html.py                             # 从既有 report_model.json 单独重渲染 HTML；不解析 Markdown
│   ├── extract_events.py                         # 后端 POST /api/extract 调用的 LLM 候选事件提取器；经 /api/confirm 后才入库
│   ├── test_collect_monthly_sources.py            # 采集映射、RSS/Atom 解析、幂等追加和人工状态保护测试
│   ├── test_monthly_report.py                    # 月报生成、模板契约与导出运行时回归测试
│   └── fixtures/source_collection/               # 离线采集测试的 ClinicalTrials.gov 与 RSS 样本
├── assets/
│   ├── everbright_medical_monthly_report_template.html  # 唯一且锁定的光大 A4 HTML 模板；可直接打开编辑与导出
│   ├── monthly-supplement-template.xlsx          # 监管、临床、资本市场、政策和日历的标准化补充数据包
│   ├── report_content_template.md                # Markdown 人工审阅骨架
│   ├── report_export_runtime.js                  # 浏览器内临时编辑、手动续页及 Markdown/Word/PDF 导出
│   ├── logo.png                                  # Skill 品牌图像资源
│   └── vendor/
│       ├── docx-9.6.1.iife.js                    # 浏览器端真实 OOXML DOCX 生成运行时
│       └── docx-9.6.1.LICENSE                    # docx 运行时 MIT 许可证
└── references/
    ├── data-sources-by-section.md                # 按月报章节组织的信息源、采集通道、核验规则与 Excel 去向
    ├── supplement-schema.md                      # Excel Sheet、字段、来源等级与匹配规则
    ├── report-sections.md                        # 月报章节、统计口径与呈现规则
    ├── workflow-collection.md                    # 任务：采集补充候选
    ├── workflow-generation.md                    # 任务：生成月报（含写作口径决策表，最重要）
    ├── workflow-template.md                      # 任务：创建 Excel 模板
    └── workflow-html-contract.md                 # HTML 模板与编辑导出契约
```
