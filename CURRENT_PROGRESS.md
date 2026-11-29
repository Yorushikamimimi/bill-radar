# bill-radar 当前进度与验收追踪（CURRENT_PROGRESS.md）

> **当前阶段**：`v2.1 + 本地服务安全加固，已公开到 GitHub`  
> **最后更新**：2026-11-29
> **协作登记**：项目起于反重力（Antigravity）开发至 v2.1；2026-11-29 起 Claude 桌面版 Code 本对话为 Claude 侧主控（管方向、讨论、验收）。

---

## 0. 停点（2026-11-29，Claude 主控）

- **在做什么**：本地模型兜底分类。规则认不出的商户，本人点按钮后才问本机 Ollama（默认 Qwen3.5-9B），本人点「采纳」才写进商户记忆，重算不调模型。
- **做到哪一步**：功能已做完并跑通，等本人看界面拍板后提交。
  - 后端：`engine/local_llm.py`（只连 127.0.0.1，临时启停 Ollama、用完卸载模型）、`engine/ai_suggest.py`、`ai_category_suggestions` 表、`/api/ai/*` 五个接口；
  - 前端：新组件 `AiSuggestPanel.tsx`，挂在总览「未分类大户速清」展开区（按钮、计时进度条、建议列表可改类再采纳／忽略）；
  - 验证：39 项测试全过，typecheck、build 通过；临时库（演示数据 + 3 个改名商户）连真实 Ollama 跑通：青禾小馆→餐饮与外卖，个人名和公司名模型如实答拿不准；采纳后规则生效、该商户离开未分类列表；跑完 `/api/ps` 为空，模型已卸载。
- **下一步**：本人看效果 → 确认后提交（推送前再问）；不满意按意见改。预览：ego 第 24 号 Space，`http://127.0.0.1:18799`（临时库，脚本在本对话 scratchpad 的 `ai_preview.py`）。
- **本人已拍板未落库**：无（「只在用时开 Ollama」已写进 DESIGN 7.2）。
- **未提交改动（都是本对话的）**：
  - 修改：`api/routes.py`、`db/repository.py`、`db/schema.py`、`tests/test_privacy_guard.py`、`frontend/src/{api.ts,types.ts,index.css,components/OverviewTab.tsx}`、`README.md`、`DESIGN.md`、`CURRENT_PROGRESS.md`；
  - 新增：`engine/local_llm.py`、`engine/ai_suggest.py`、`tests/test_ai_suggest.py`、`frontend/src/components/AiSuggestPanel.tsx`。
- **别碰的东西**：`data/` 里的真实账本；本机 Ollama 里的其他模型（`nomic-embed-text` 可能有别的项目在用）。

## 1. 当前状态与本地启动方式

- **当前状态**：`bill-radar` v2.1 全部功能已实测验收通过，并已完成只读个人账单问答 Agent 支撑层建设——涵盖统一自定义风格下拉器（`CustomSelect` / `CategorySelect`）、可持久化自定义分类、`DrilldownDrawer` 降噪与标题主次反转、聚合平台子店保护与 `平台::子店` 记忆、通用中文菜系/业态/快递/文印/通信语义识别与正则兜底、`TransactionsTab` 全宽表+行内改类+视口固定滑出抽屉、自定义关键词规则（`keyword_category_rules` / `C2c`）与误剔除恢复计入（`U3 force_expense`）、总览面板规则直改能力，以及**个人账单问答提示词规范（[prompts/bill_qa_agent.md](prompts/bill_qa_agent.md)）、Workspace Skill（[.agents/skills/bill-qa/SKILL.md](.agents/skills/bill-qa/SKILL.md)）和严格只读离线查询 CLI（`python -m bill_radar.qa_query`）**；全量 **39 项**自动化测试通过（前端未构建时页面托管测试自动跳过）。2026-11-29 补了本地服务安全加固：静态文件路径穿越、跨站改写请求、DNS 重绑定均已拦截，API 请求串行访问数据库。
- **本地启动**：
  - 2026-11-29 核对时 `18765` 上没有在跑的服务（不再是常驻状态）；需要时手动启动，监听 `http://127.0.0.1:18765`：
  ```bash
  uv run bill-radar   # 在项目根目录执行
  ```
  （若 `18765` 被占用会自动顺延到下一个空闲本地端口，也可通过 `uv run bill-radar --port <端口>` 手动指定；服务启动时会自动兼容迁移旧库并重算规则）。
- **仓库**：公开仓库 <https://github.com/Yorushikamimimi/bill-radar>（`main`，MIT）。2026-11-29 发布检查：当前文件与全部历史未见密钥、真实账单；旧提交 `1e6e7cb` 里有本机路径 `/Users/yang`，本人同意保留。
- **已严格遵守约束**：未加载任何个人真实账单或外部 Obsidian 档案库；未新增任何未经审批的 Python / npm 依赖。
- **后续可选迭代**：
  - 全量重算耗时随数据量超线性增长（合成数据：2016 条 0.33 秒、6000 条 2.51 秒），数据多了要改增量重算；
  - 大文件拆分（`OverviewTab.tsx` 1185 行，`pipeline.py`、`routes.py` 各约 800 行）；
  - 本地 Ollama 辅助分类（未拍板）：只给规则认不出的商户提建议，结果存进商户记忆，不进重算；接入要先给隐私守卫开 `127.0.0.1:11434` 例外。11-29 用 60 条自编合成商户小测（脚本在临时目录，未入库）：
    - 只用规则 49/60；规则认不出再交给 Qwen3.5-9B 时 56/60，补对 7 个餐馆／茶饮，5 个无法判断的商户都留在“其他消费”；每条约 0.47 秒，加载后约占 4.8GB，闲置 5 分钟自动卸载。
    - 单独用向量近邻法：nomic-embed-text 18/60（中文基本不行），qwen3-embedding:0.6b 39/60，bge-m3 44/60（加载后约 0.7GB）。规则加向量时，5 个无法判断的商户全被乱分，必须另设“拿不准就留空”机制。
    - 结论：兜底分类首选 Qwen3.5-9B；向量模型要升级的话选 bge-m3。样本少、标签由我编写，只能当方向参考。
  - 其他功能／界面想法（11-29 记录，未拍板，等本人挑）：
    - 账单完整性提示：标出哪个月缺了哪个渠道的账单，避免漏导入导致净花销偏低；
    - 账本一键备份与恢复：数据只存在本机，硬盘坏了就没了；
    - 月度回顾：和上月比，哪些分类、商户变化最大；
    - 订阅下次扣款提醒：导出成日历文件（`.ics`）；
    - 待复核区批量确认，加键盘快捷键；
    - 总览页拆成几块（现在一页太长），README 补演示数据截图；
    - 银行 PDF 对账单导入（DESIGN 里原定后续版本）。
  - 实测真实账单在 12 类词库 + 速清记忆规则下的分类覆盖率，补充更细分的长尾商户词；
  - 结合实际自然语言消费提问反馈，持续微调 `prompts/bill_qa_agent.md` 与 `bill_radar.qa_query` 查询参数。

---

## 2. 已拍板产品决策速览（1A – 5A）

| 编号 | 决策主题 | 确认结果 |
| :--- | :--- | :--- |
| **1A** | 1.0 首批支持账单格式 | 微信（`.xlsx`/`.csv`/加密 `.zip`）+ 支付宝（GBK `.csv`/加密 `.zip`）+ 通用银行卡/海外信用卡 CSV 映射 |
| **2A** | 交付与运行形态 | 本地 Python（FastAPI）+ 本机 SQLite + 轻量 Web UI，强制仅绑定 `127.0.0.1` |
| **3A** | 分类与防刺客引擎 | 1.0 纯确定性规则引擎 + 内置词库 + 周期/浮动算法，预留 2.0 本地 Ollama 抽象接口 |
| **4A** | 数据生命周期 | 本机 SQLite 增量账本（幂等叠加、跨月越用越准）+ Markdown/CSV 月报导出 |
| **5A** | 灰色脏账单处置 | 高置信自动剔除/冲减 + 灰色地带（AA 互转/微差重复/模糊退款）进“10 秒待复核区” |

---

## 3. 分阶段里程碑计划（M1 – M5）

| 阶段 | 交付内容 | 状态 | 机器验收门槛 |
| :--- | :--- | :--- | :--- |
| **M0** | 开源积木调研、产品决策拍板、输出 `DESIGN.md` 与 `CURRENT_PROGRESS.md` | **已完成** | 用户已确认 `DESIGN.md` 与依赖白名单 |
| **M1** | 仓库基础骨架、`.gitignore` 隐私隔离、`uv`/`pnpm` 依赖初始化、`tests/generate_fixtures.py` 假数据与 `golden_truth.json` 生成、`test_privacy_guard.py` | **已完成** | `uv run python tests/generate_fixtures.py --check` 通过；`test_privacy_guard.py` 4/4 通过 |
| **M2** | 多渠道解析器（微信 `.xlsx`/`.csv`/加密 `.zip`、支付宝 GBK `.csv`/加密 `.zip`、通用 CSV 列映射模板）+ 三级离线汇率 + SQLite 6 表幂等入库 | **已完成** | `test_parsers.py` 5/5 通过，覆盖编码乱码/加密包/重叠区间幂等去重 |
| **M3** | 核心脏账单对账引擎（R1–R7 规则流水线 + 完整证据链 `rule_trace_json` + 人工复核覆盖实时重算） | **已完成** | `test_reconcile_engine.py` 2/2 通过，3 个月假数据净花销与黄金真值 **1 分不差** |
| **M4** | 订阅防刺客雷达（内置词库 + 跨月周期/±8% 浮动聚簇 + 涨价/复扣告警）+ Markdown/CSV 导出 + FastAPI 完整 API 与 E2E 测试 | **已完成** | `test_subscriptions.py` 2/2、`test_api_e2e.py` 3/3 通过 |
| **M5** | 轻量本地 Web UI（拖拽导入/密码弹窗/CSV映射向导、净花销瀑布图、10 秒待复核区、防刺客雷达、证据链审计表）+ 单命令一体化启动 | **已完成** | `pnpm --dir frontend typecheck && pnpm --dir frontend build` 零错误；FastAPI 托管构建产物与 CSP 校验通过 |
| **M6 (v2.0)** | 12 类精细词库 + `merchant_category_rules`/`category_budgets` 持久化表 + `~/Downloads` 本地扫描器 + 总览下钻抽屉/未分类速清/大额及非消费隔离/商户 Top 10/跨月趋势/预算红线 | **已完成** | `test_v2_features.py` 6/6 通过；`uv run pytest -v` 共 22/22 通过；前端类型检查与构建通过 |
| **v2.1** | 自定义下拉框 + 持久化自定义分类 + `DrilldownDrawer` 主次重构 + 聚合平台子店保护 + 名称语义扩充与 `C3` 轨迹 + 全宽明细与固定抽屉 + 关键词规则（`C2c`）与 `U3` 误剔除恢复 | **已验收** | 新增 4 项端到端用例；`uv run pytest -v` 共 **26/26** 通过；前端类型检查与构建通过 |

---

## 4. 全合成假数据测试集清单（100% 合成，零真实隐私）

| 样本文件名 | 格式与编码 | 模拟脏账单与边界场景 | 关键黄金验收预期 |
| :--- | :--- | :--- | :--- |
| `tests/fixtures/wechat_2026_08_10.xlsx` | `.xlsx`（含 16 行微信顶部统计头与 `¥` 金额） | 招行绑卡消费、零钱通转入、信用卡还款、全额退款（含状态字+独立退款行双出现）、部分退款、好友 4 小时内 AA 转账收款、网易云连续包月 ×3 | 零钱通与还款自动剔除；全额退款不双重冲减；部分退款精确扣除；AA 收款进入待复核区 |
| `tests/fixtures/wechat_protected_2026_10.zip` | 加密 `.zip`（提取码 `123456`，内含 10 月 `.csv`） | 与 `.xlsx` 存在 10 月初重叠记录，用于测试内存解压与业务指纹幂等去重 | 解压成功且密码不落盘；重叠流水自动跳过，无重复入库 |
| `tests/fixtures/alipay_2026_08_10.csv` | `GB18030/GBK` CSV（顶部 20+ 行说明、尾部空格与汇总行） | 花呗消费与还款、地铁乘车码 0 元授权+延迟合并扣款、NFC 交通卡充值、淘宝部分退款、88VIP/网盘续费 | GBK 正确无乱码；花呗还款去重；0 元授权过滤；交通卡标注 `prepaid_transit` |
| `tests/fixtures/cmb_credit_2026_08_10.csv` | `UTF-8` 银行信用卡 CSV | 延迟 1–2 天入账的 `财付通-XX` / `支付宝-XX` 重复扣款、银行立减 1.50 元灰色重复、独立线下消费、带原生人民币金额的外币消费 | 金额一致且有通道线索的自动标 `excluded_dup`；立减 1.50 元差额入待复核区；原生 CNY 优先保留 |
| `tests/fixtures/overseas_card_2026_08_10.csv` | `UTF-8` 纯美元账单 CSV（无自带 CNY） | `OPENAI *CHATGPT` ×3（`$20`）、`ANTHROPIC CLAUDE.AI` ×3（`$20`）、`CURSOR AI` 首月单月出现、冷门 `ACME DEVCLOUD *9921` 跨月浮动扣款、Spotify 涨价 25% | 自动匹配静态月度参考汇率并打徽章；Cursor 单月即被词库捕获；冷门工具靠周期聚簇捕获；Spotify 触发涨价预警 |

---

## 5. 机器自验命令与最近一次实测结果

```bash
# 1. 验证全合成假数据生成器与 golden_truth.json 确定性对齐
uv run python tests/generate_fixtures.py --check

# 2. 运行全量后端测试（含隐私守卫 + 解析器 + R1-R7 黄金真值 + 防刺客雷达 + API E2E + 静态托管 CSP）
uv run pytest -v

# 3. 运行前端类型检查与纯离线静态构建
pnpm --dir frontend typecheck && pnpm --dir frontend build
```

- **最近实测结果（2026-11-29）**：`uv run pytest` 34 passed；干净导出副本 33 passed + 1 skipped（未构建前端）；`generate_fixtures.py --check` 通过。以下为 11-23 记录：
  - `uv run python tests/generate_fixtures.py --check`：通过（5 个合成样本与 `golden_truth.json` 确定性一致）
  - `uv run pytest -v`：**31 passed**（`test_privacy_guard.py` 4/4、`test_parsers.py` 5/5、`test_reconcile_engine.py` 2/2、`test_subscriptions.py` 2/2、`test_api_e2e.py` 3/3、`test_v2_features.py` 10/10、`test_qa_query.py` 5/5）
  - `pnpm --dir frontend typecheck && pnpm --dir frontend build`：通过（`tsc --noEmit` 零报错，Vite 成功产出 `frontend/dist`）

---

## 6. 变更日志（Changelog）

| 日期 | 阶段 | 变更摘要 |
| :--- | :--- | :--- |
| 2026-11-23 | M0 | 完成开源积木调研与 5 项产品取舍拍板（1A–5A）；输出唯一架构设计文档 [DESIGN.md](DESIGN.md) 与进度追踪文档 [CURRENT_PROGRESS.md](CURRENT_PROGRESS.md)。 |
| 2026-11-23 | M1–M5 | 完成 `.gitignore` 与依赖初始化（`uv` + `pnpm`）；实现 3 个月合成假数据生成器、SQLite 6 表幂等账本、微信/支付宝/加密 ZIP/通用 CSV 解析器、R1–R7 确定性对账流水线、三层订阅防刺客雷达、Markdown/CSV 导出、FastAPI 全接口以及离线 React Web UI，并通过全量自动化验证。 |
| 2026-11-23 | M5-fix | 排查本机 `8765` 占用后将默认端口切至空闲端口 `18765`，新增 `--port` 参数与 `127.0.0.1` 自动顺延空闲端口探测，补充端口顺延单测并全部通过（16 passed）。 |
| 2026-11-23 | M6 (v2.0) | 升级 12 类本土生活+AI订阅词库；新增 `merchant_category_rules` / `category_budgets` 持久化表与无损启动迁移重算；实现 `non_expense`/`fixed_large` 大额与非消费标记、总览分类/商户下钻改类抽屉（`DrilldownDrawer`）、未分类大户速清、商户 Top 10、跨月趋势对比与本地 `~/Downloads` 安全扫描导入；全量自验通过（22 passed）。 |
| 2026-11-23 | v2.1 | 自研 `CustomSelect` / `CategorySelect` 替换原生下拉框并支持内联新建持久化自定义分类（`custom_categories`）；新增 `engine/display.py` 剥离平台与长订单号后缀并反转 `DrilldownDrawer` 主次排版、默认折叠详情/轨迹；新增美团等聚合平台防误锁保护与 `平台::子店` 记忆规则；扩充常见茶饮/餐馆/文旅长尾词并全量自验通过（24 passed）。 |
| 2026-11-23 | v2.1-sem | 扩充通用中文菜系/业态/快递/文印/通信语义词库并新增二级正则结构匹配兜底与 `C3` 规则轨迹；修复纯 `商户单号...` 字符串作为主标题的展示回退；全量自验通过（25 passed）。 |
| 2026-11-23 | v2.1-edit | 修复全量明细表滚动后右侧详情空白及金额列裁切（改用全宽表 + 视口固定滑出抽屉 + 行内直接改类）；新增自定义关键词规则（`keyword_category_rules` / `C2c`）、`tx_type` 降权优先匹配商品/商户、`U3 force_expense` 误剔除恢复计入，以及总览页关键词/商户规则直改能力；全量自验通过（26 passed）。 |
| 2026-11-23 | v2.1-git | 完成本地 Git 仓库初始化（`main` 分支，无 remote、未 push）、`.gitignore` 隐私规则强化（覆盖 `*.sqlite*`、`-wal`/`-shm`、日志、月报与导出明细）及 v2.1 基准初始提交（`1e6e7cb`）。 |
| 2026-11-23 | v2.1-qa | 新增 `LedgerRepository(..., readonly=True)`（`mode=ro` + `PRAGMA query_only = ON`）与严格只读离线查询 CLI `backend/bill_radar/qa_query.py`（`summary` / `transactions` / `inspect` / `merchants`）；维护账单问答唯一规范提示词 `prompts/bill_qa_agent.md` 与工作区 Skill `.agents/skills/bill-qa/SKILL.md`，强制执行「先读整理摘要 → 再查完整原账 → 透明口径回答」两阶段工作流；补充 5 项全合成测试并全部通过（31 passed）。 |
| 2026-11-29 | 安全+公开 | Claude 主控：修复路径穿越／跨站改写／DNS 重绑定并加 API 串行锁（新增 `test_security.py`）；去掉 httpx 弃用提醒；文档改相对路径；新增 README 与 MIT；建公开仓库并推送。 |

---

## 7. v2.1 实测反馈完成情况（已全部落地并验证）

以下需求源自 v2.0 实测反馈（已严格保持零真实隐私数据），现已全部完成实现与验证：

- **P0-1 自定义风格下拉选择器（已替换原生 `<select>`）** ✅
  - 封装零外部依赖的 `CustomSelect.tsx` / `CategorySelect.tsx`（Portal 视口安全定位 + 向上自动翻转），已替换顶栏、未分类速清、趋势图、侧边下钻抽屉及全量明细表中的原生 `<select>`。
- **P0-2 支持自定义分类（已落地）** ✅
  - 后端新增持久化表 `custom_categories`（清空账本保留；删除级联清理引用并重算）与 `/api/categories` 增删查接口；前端分类下拉框底栏内置「+ 新建自定义分类」，支持当场创建并直接选用。
- **P0-3 侧边下钻抽屉（`DrilldownDrawer`）卡片简化与主次重构（已落地）** ✅
  - 通过 `engine/display.py` 剥离 `-美团买单-美团App-<长订单号>` 等噪声后缀，真实商品名/店名作为大号粗体主标题，缩小弱化平台名，次级标签与完整原始信息统一收纳至「详情」折叠面板。
- **P1 增强项（均已落地）** ✅
  - **聚合平台防误记与子店拆分**：未分类速清对美团/淘宝/拼多多/京东等引导展开按子店分别归类，单笔改类记忆沉淀为 `平台::子店` 规则（`C2a` 优先于 `C2b`），防止锁死整平台；
  - **扩充默认词库长尾词**：已补充常见茶饮、快餐餐馆及景区/演出/门票等通用本土关键词至 `categories.yaml`。
