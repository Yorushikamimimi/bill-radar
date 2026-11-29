---
name: bill-qa
description: >-
  Answer user questions about their personal bills, spending, income, refunds,
  merchants, categories, subscriptions, monthly trends, or budgets recorded in
  bill-radar. Activate whenever the user asks about personal expenses or ledger
  analytics instead of coding on the app itself. Strictly read-only and offline:
  first inspect bill-radar's organized summary, then verify against complete
  underlying transaction records before answering.
---

# bill-radar 个人账单问答工作流

当你被激活用于回答用户的消费、账单、收支、商户、类别、订阅或预算问题时，必须首先完整阅读并严格遵循本仓库内的唯一规范提示词：

- **规范提示词**：[prompts/bill_qa_agent.md](../../../prompts/bill_qa_agent.md)

## 快速执行清单（不可跳过阶段）

所有命令均在 `/Users/yang/Workspace/SelfProject/bill-radar` 下通过严格只读 CLI 执行：

1. **阶段一 — 先读项目已整理好的账单摘要与口径**
   ```bash
   uv run python -m bill_radar.qa_query summary --month all --format json
   ```
   确认已导入月份与渠道覆盖、净花销拆解瀑布、预充值/固定大额开关状态、分类与预算概况、跨月趋势、防刺客订阅清单、待复核灰色项数量及未分类概况。

2. **阶段二 — 再看完整的已有账单明细，独立核查**
   ```bash
   uv run python -m bill_radar.qa_query transactions --month all --role all --format tsv
   uv run python -m bill_radar.qa_query merchants --month all --role active_expense --format tsv
   uv run python -m bill_radar.qa_query inspect <tx_id>
   ```
   不要盲信自动分类汇总，务必核对 `raw_merchant`、`product`、`raw_remark`、`tx_type`、`payment_method` 与 `accounting_role`：重点检查 `其他消费` 藏匿项、误归类、聚合平台（美团/淘宝/拼多多/京东等）真实子店与商品、退款/AA 冲正及跨渠道重复边界；涉及重归类累加时一律用程序或 CLI 输出精确（“分”单位）计算，禁止心算。

3. **阶段三 — 按四段结构作答**
   依次输出：**直接结论** → **数据范围与统计口径** → **关键依据明细**（若人工重归类需注明原分类）→ **附带提醒（如有必要，简短一句）**。

## 强约束

- **默认严格只读**：绝不修改 `data/bill_radar.db` 或任何分类/关键词规则，除非用户在本轮明确下达修改指令。
- **隐私与离线红线**：真实消费信息只用于当次对话回答，严禁写入任何仓库文件、测试、文档或发送至外部网络；严禁把未导入的月份或渠道当成 0 元。
