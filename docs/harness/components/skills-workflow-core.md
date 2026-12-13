# 组件百科：工作流核心技能（`workflow-core`，10 个）

> **所属模块**：`modules/workflow-core/skills/`（归属 `eng-flow` 插件，跨项目资产路径统一基于 `~/.gemini/config/plugins/eng-flow/`）  
> **整体职责**：负责“动手写代码之前”的全部工作——决定任务分档、厘清模糊需求、做需求访谈、梳理术语与架构决策、写规格书（Spec）并拆成可执行工单（Tickets）。

---

## 1. `eng-flow`

- **基本认知**：整个工作流体系的**总调度路由器**（`modules/workflow-core/skills/eng-flow/SKILL.md`，附属参考：`references/GLOSSARY-AND-ADRS.md`、`references/TRACKER-ROUTING.md`）。状态：`enabled-active`（自动触发或 `/eng-flow`）。
- **通俗解释**：医院里的“分诊台”。你带着问题来，它先判断是“小擦伤（S 级）”直接贴创可贴，还是“中等手术（M 级）”需要先拍片制定方案，还是“大型联合会诊（L 级）”需要拆成多个小组分阶段推进。类比边界：它不仅分诊，还会全程监督每个环节有没有拿到真实检验报告（实证门禁）。
- **专业原理**：将软件工程任务按改动面与风险分为 S / M / L 三档，以及 4 条高目标专项线（`perf-100x`、`cut-half`、`prove-invariants`、`harden-tests`）和独立的 `skill-engineering` 技能工程线；强制执行三项底线：① 自动调用的下游技能必须允许模型触发；② 常规技术决策自主推进，仅在产品意图、阶段交接、不可逆操作或 2 次熔断时暂停等人类；③ 严禁“靠文字自信交付”，必须有真实命令/测试证据。
- **使用方式**：提出任何多步开发、新功能、重构或技能工程任务时自动激活；也可直接说“按 eng-flow M 级推进”。纯聊天、单次问答或只调用单个小工具时不要用它。
- **运行过程与预期结果**：先用一句话说明选定的档位与理由 → 依次串联该档位对应的下游技能 → 在 M/L 级方案冻结和交付前自动启动独立上下文的 `User-Advocate`（用户代言人）审查。成功标志：输出清晰的阶段进展、实测命令结果，并在关键闸门停顿确认。
- **限制与排障**：若 S 级执行中途发现跨了超过 3 个文件或改了公共接口，必须中途升级为 M 级；若下游技能标了 `disable-model-invocation: true`，`eng-flow` 只能推荐给用户，不能自动塞进无人流水线。
- **真实示例**（静态核查）：输入“给仓库增加一个文档同步检查脚本并接入 CI，按 eng-flow 推进” → 系统判定为 M/L 级，先调查现状、设计契约与接口、TDD 实现、实证验证后提交 PR。

---

## 2. `in-your-own-words`

- **基本认知**：需求复述确认技能（`modules/workflow-core/skills/in-your-own-words/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：开工前把你的要求“用大白话复述一遍”，防止你和 AI 理解岔了。
- **专业原理**：在写代码前提取用户的真实目标、底层问题和隐含假设，用简明语言重述并等待确认（在 S 级且目标毫无歧义时可缩减为 1 句话不暂停）。
- **使用方式**：输入 `/in-your-own-words` 或在动手前要求“先用你自己的话复述我的需求”。不适用于需要多轮深度追问的复杂设计（那该用 `grill-with-docs`）。
- **预期结果与限制**：输出“目标 + 根因问题 + 关键假设”三段简报；若发现需求矛盾，会逐字引用冲突点并停顿。
- **示例**（静态核查）：“用 `/in-your-own-words` 确认一下我们要改的缓存失效逻辑”。

---

## 3. `reframe`

- **基本认知**：专业视角重构与术语赋能技能（`modules/workflow-core/skills/reframe/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：当你心里有个模糊想法、但不知道行业里这叫什么名字时，它帮你把“土话”翻译成“行话”，顺便告诉你同行踩过哪些坑。
- **专业原理**：识别问题对应的计算机/工程领域标准术语，映射相邻领域的成熟解法，指出用户未提及的隐藏风险，并输出精确重写后的问题陈述。
- **使用方式**：输入 `/reframe` 或说“帮我梳理一下这个想法的专业术语和盲点”。若概念已很清晰只是缺少执行细节，改用 `sharpen`。
- **预期结果与限制**：只重构问题定义，不直接写代码。
- **示例**（静态核查）：“我想做一个每次改完脚本就自动拦住没更新说明书的东西，`/reframe` 帮我重新定义一下”。

---

## 4. `sharpen`

- **基本认知**：提示词与任务深化技能（`modules/workflow-core/skills/sharpen/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：把一句笼统的“帮我做个好用的检查工具”，打磨成一份带专家标准、一手资料清单和明确验收条件的“精确施工指令”。
- **专业原理**：补充该领域的专家实践、一手参考来源、具体方法和外部可验证标准，重写提示词后**停下来不直接执行**，供用户审阅。
- **使用方式**：输入 `/sharpen` 或在感觉需求太泛时使用。不用于替代多轮需求访谈（`grill-with-docs`）。
- **预期结果与限制**：产出高密度可执行 Prompt；必须经用户确认后再进入实施。
- **示例**（静态核查）：“帮我 `/sharpen` 这段性能排查任务描述”。

---

## 5. `grill-with-docs`

- **基本认知**：结合仓库文档的深度需求访谈技能（`modules/workflow-core/skills/grill-with-docs/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：开工前的一场“产品经理深度对谈”——AI 先翻完你仓库里已有的文档和代码，再一个问题一个问题地追问你，把模棱两可的产品意图彻底问清楚。
- **专业原理**：`eng-flow` M/L 级新功能的核心人类在环（HITL）入口。它先读取项目现有文档、术语表与架构决策（ADR），避免问出代码里已有答案的蠢问题，再围绕用户价值、边界条件、失败兜底逐项锁定决策。
- **使用方式**：由 `eng-flow` 在新功能或设计不明确时自动触发，或手动 `/grill-with-docs`。**按 `eng-flow` 铁律，产品意图访谈不得压缩或跳过。**
- **预期结果与限制**：产出一份无歧义的产品决策结论，直接喂给后续的 `architect` 和 `to-spec`。
- **示例**（静态核查）：“我要新增一个自动备份插件配置的功能，先跑 `grill-with-docs` 对齐方案”。

---

## 6. `grilling`

- **基本认知**：通用方案压力测试追问技能（`modules/workflow-core/skills/grilling/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：请一位严厉的评审官对你的想法“连环拷问”，专门挑漏洞、追边界。
- **专业原理**：沿着决策树的每一条分支逐个提问并给出推荐选项，直到所有共享假设都达成一致。与 `grill-with-docs` 的区别：`grilling` 更通用，不绑定仓库文档预读步骤；与 `grill-me`（`utilities`）的区别：`grilling` 允许模型在工作流中自动调用，而 `grill-me` 仅限用户显式触发。
- **使用方式**：输入 `/grilling` 或说“帮我压力测试一下这个设计方案”。
- **预期结果与限制**：多轮一问一答，输出收敛后的决策清单。
- **示例**（静态核查）：“我打算把双层文档门禁拆成两个脚本，用 `/grilling` 拷问一下这个方案”。

---

## 7. `domain-modeling`

- **基本认知**：领域术语与架构决策建模技能（`modules/workflow-core/skills/domain-modeling/SKILL.md`，附属模板：`ADR-FORMAT.md`、`GLOSSARY-FORMAT.md`）。状态：`enabled-active`。
- **通俗解释**：帮项目建“统一黑话词典（`GLOSSARY.md`）”和“重大决定备忘录（`docs/adr/`）”，防止三个月后自己和 AI 都忘了当初为什么这么设计。
- **专业原理**：基于领域驱动设计（DDD）的统一语言（Ubiquitous Language）原则，维护术语定义与禁用近义词（`_Avoid_`），并用标准 ADR（Architecture Decision Record，架构决策记录）格式记录“背景 → 方案对比 → 最终决策 → 后果”。
- **使用方式**：讨论核心概念命名、新增/修改 `GLOSSARY.md` 或撰写 ADR 时自动触发或 `/domain-modeling`。
- **预期结果与限制**：更新 `GLOSSARY.md` 或在 `docs/adr/` 生成带编号的 ADR 文件（如仓库中已存在的 `docs/adr/2026-12-11-0003-hard-gates-and-pluggable-orchestration.md`）。
- **示例**（静态核查）：“把‘双层强制文档闸门’记入 `GLOSSARY.md` 并写一份 ADR”。

---

## 8. `wayfinder`

- **基本认知**：超大型模糊项目的路线图与决策工单规划技能（`modules/workflow-core/skills/wayfinder/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：面对一团乱麻的大工程时，先不急着写详细规格，而是画一张“探路地图”，把必须先想明白的关键问题拆成一个个“决策工单”。
- **专业原理**：`eng-flow` L 级面对大而模糊范围时的前置探索器；按 `TRACKER-ROUTING.md` 自动选择本地 `.scratch/` 或远程 GitHub Issue 作为工单载体，支持把纯查资料的任务拆成后台 `research` 子代理工单。
- **使用方式**：在 L 级大项目范围极不清晰时由 `eng-flow` 触发，或手动 `/wayfinder`。
- **预期结果与限制**：产出分阶段路线图与决策工单；注意其后台研究工单依赖 `research` 技能（已在 `contracts/external-dependencies.json` 记录依赖策略）。
- **示例**（静态核查）：“我们要重构整个跨平台安装体系，范围很大还不清楚，先跑 `/wayfinder`”。

---

## 9. `to-spec`

- **基本认知**：规格说明书（Spec）综合生成与发布技能（`modules/workflow-core/skills/to-spec/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：把前面聊明白的需求、技术方案和验收标准，整理成一份正式的“施工图纸”，让下一个新窗口的 AI 拿起来就能看懂并照着干。
- **专业原理**：不进行额外访谈，直接综合当前对话上下文与代码库事实，输出包含用户故事（User Stories）、实现决策、模块契约与实证验收标准的结构化 Spec，并按 `TRACKER-ROUTING.md` 发布到 Issue 或 `docs/specs/`。
- **使用方式**：设计讨论收敛后输入 `/to-spec`，或由 `eng-flow` L 级设计阶段自动衔接。需求尚未理清时不要用它（应先跑 `grill-with-docs`）。
- **预期结果与限制**：生成可脱离当前对话独立阅读的 Spec 文档（如仓库内已存在的 `docs/specs/2026-12-11-eng-flow-v1-architecture-spec.md`）。
- **示例**（静态核查）：“方案已经对齐，运行 `/to-spec` 生成正式规格书”。

---

## 10. `to-tickets`

- **基本认知**：垂直切片工单拆解技能（`modules/workflow-core/skills/to-tickets/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：把厚厚一张“施工图纸（Spec）”切成几块可以独立施工、每块都能跑通验收的“小任务卡（Tickets）”，并标明谁必须先做、谁可以并行做。
- **专业原理**：采用“垂直曳光弹切片（Vertical Tracer-Bullet Slices）”原则（拒绝按前端/后端横切导致半成品无法验证），生成带显式阻塞依赖边（blocking edges）的工单 DAG，发布到本地文件或 GitHub 子 Issue，供后续 `implement-spec` 并行调度。
- **使用方式**：Spec 定稿后输入 `/to-tickets`，或由 `eng-flow` L 级自动触发。
- **预期结果与限制**：产出一组带编号、依赖关系和单测验收标准的工单列表；不负责写代码（写代码由 `implement` / `implement-spec` 负责）。
- **示例**（静态核查）：“把这份规格书用 `/to-tickets` 拆成可并行实施的工单”。
