# Healthcare Intelligence MCP Server

把 `monitor-healthcare-intelligence` 的 SQLite 数据库（`healthcare_intelligence.sqlite3`）
和每日看板（`dashboard-data.json`）暴露为 MCP 工具，供 WorkBuddy / codex / claude
等任意 Agent 读取**已清洗、已去重、带原文链接**的医疗行业事实。

## 设计要点

- **只读**：以 `mode=ro` 连接数据库，拒绝任何写操作。
- **路径固定**：数据库 / 看板目录只来自环境变量（`HCI_DB_PATH` / `HCI_DATA_DIR`），
  不接收用户传入的任意路径，避免路径穿越。
- **强制原文链接**：每条事实都带 `sources`（name + url + rating），并派生
  `has_source_link` 标记。调用方可用 `only_linked=True` 只取可追溯事实——
  把"强制原文链接"规则固化在数据边界。
- **单代码库，两种 transport 一键切换**：
  - `stdio`（默认）：无常驻进程，Agent 会话按需拉起，零成本。
  - `sse`：集中式网络服务，供团队多机共享（需一台常驻机器）。

## 安装

```bash
pip install -r requirements.txt
# 或
pip install fastmcp
```

## 配置（环境变量）

| 变量 | 必填 | 说明 |
|---|---|---|
| `HCI_DB_PATH` | 是 | `healthcare_intelligence.sqlite3` 的绝对路径 |
| `HCI_DATA_DIR` | 否 | runtime 的 `data` 目录（供 `get_daily_dashboard` 读取每日看板） |

## 启动

```bash
# 本地模式（默认，WorkBuddy 通过 mcp.json 拉起）
HCI_DB_PATH=/abs/path/healthcare_intelligence.sqlite3 python server.py

# 网络模式（团队共享，需常驻机器）
HCI_DB_PATH=/abs/path/healthcare_intelligence.sqlite3 \
  python server.py --transport sse --port 8000
```

## 注册到 WorkBuddy

把下方内容合并进 `~/.workbuddy/mcp.json`（示例见 `mcp-config-example.json`），
然后在连接器面板点"信任"该 server 即可。

```json
{
  "mcpServers": {
    "healthcare-intelligence": {
      "command": "/path/to/python-with-fastmcp",
      "args": ["/path/to/healthcare-monthly-report/mcp-server/server.py"],
      "env": {
        "HCI_DB_PATH": "/path/to/monitor-runtime/intelligence/healthcare_intelligence.sqlite3",
        "HCI_DATA_DIR": "/path/to/monitor-runtime/data"
      }
    }
  }
}
```

> 注意：`HCI_DB_PATH` 必须是绝对路径。stdio 模式下 Python 解释器需已安装 `fastmcp`。把上面路径替换为你本机的真实路径后，在 WorkBuddy 连接器面板点"信任"该 server 才会真正拉起。本机可用的完整配置见 `~/.workbuddy/mcp.json`。

## 工具列表

| 工具 | 作用 |
|---|---|
| `search_medical_news` | 检索数据库（关键词 / 日期区间 / 一级分类 `category` / 二级分类 `subcategory` / 仅带链接 / 条数限制） |
| `get_record` | 按 `record_id`（`events:42` / `articles:17`）取单条事实及全部来源链接 |
| `get_daily_dashboard` | 读取某天每日资讯看板 |
| `list_sections` | 按 `level_1_category` 统计各章节事件数 |
| `get_stats` | 某月覆盖天数、事件数、金额披露率等概览 |

分类体系（已固化在数据库，无需在提问时指定）：

- **一级（四大类 + 综合）**：`1. 创新药` / `2. 医疗器械` / `3. 医疗服务` / `4. 消费医疗与医美` / `其他/综合`
- **二级（示例小类）**：创新药下的小分子、生物药/ADC、CGT、AI制药、合成生物、CXO；消费医疗下的减重代谢、医美、营养保健、辅助生殖、睡眠等 30+ 个小类
- **事件家族**：`financing` / `clinical` / `regulatory`

提问时直接说想看什么（如"减重赛道最近两个月""创新药和医疗器械重点写"），由 agent 自行按分类过滤，不必罗列分类名。

## 与月报生成的关系

此 server 是**数据接入层**，不是**报告生成层**。它保证所有 Agent 都能拿到
干净、带链接、已去重的事实；月报的结构、统计与 QA 护栏仍由
`scripts/monthly_report.py` 的确定性生成器负责。两者各管一段，互不替代。
