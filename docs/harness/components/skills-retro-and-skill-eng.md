# 组件百科：复盘、高目标与技能工程（11 个）

> **涵盖模块**：`modules/retro-and-high-ambition/skills/`（8 个） + `modules/skill-engineering/skills/`（3 个，脚本与编排入口均已对齐跨项目插件根寻址）  
> **整体职责**：前者负责项目复盘、文档去散文化、架构深化和 4 条高目标专项攻坚；后者负责 Agent Skill 本身的“设计 → 基准测试 → 独立审计 → A/B 实证评测 → 发布门禁”全生命周期。

---

## 第一部分：复盘与高目标专项（`retro-and-high-ambition`，8 个）

### 1. `retro`
- **基本认知**：会话复盘与护栏沉淀技能（`modules/retro-and-verify` 实位于 `modules/retro-and-high-ambition/skills/retro/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：每次大任务结束后开个“复盘会”，把踩过的坑变成自动检查规则，确保以后不会再犯第二次。
- **专业原理**：分析本轮会话和仓库现有护栏，按优先级提出环境改进方案，遵循“机械化优先”原则——先把反复出现的错误固化为 lint、类型检查、CI 或属性测试，实在不能机械化的才写进文档。
- **使用方式**：PR 合并后或阶段结束时调用 `/retro`。
- **预期结果与限制**：产出按收益排序的改进清单；不直接替代 `skill-optimizer` 审计技能包。
- **示例**（静态核查）：“本次治理体系上线后跑一次 `/retro`，看哪些人工检查还能自动化”。

### 2. `writing-for-agents`
- **基本认知**：面向 AI 代理的文档编写规范技能（`modules/retro-and-high-ambition/skills/writing-for-agents/SKILL.md`，附属：`SKILL-MECHANICS.md`）。状态：`enabled-active`。
- **通俗解释**：教你怎么写给 AI 看的说明书（如 `AGENTS.md`、`SKILL.md`）——写得太啰嗦会占满 AI 记忆还分散注意力，写得太模糊 AI 又会乱猜。
- **专业原理**：基于渐进披露、低 token 开销和高触发精度原则，规范指令层级、触发描述（frontmatter）与反例边界。
- **使用方式**：新建或精简 `AGENTS.md`、`SKILL.md` 时自动触发或 `/writing-for-agents`。
- **预期结果与限制**：输出精简高信噪比的 Agent 指令文本。

### 3. `no-prose`
- **基本认知**：散文规则消除与机械化审计技能（`modules/retro-and-high-ambition/skills/no-prose/SKILL.md`，附属：`references/ablation-protocol.md`）。状态：`enabled-user-only`（**仅用户显式 `/no-prose` 调用**）。
- **通俗解释**：定期给 `AGENTS.md` 和规范文档“减肥”——凡是能用脚本/检查工具拦住的规矩，就改成程序检查，再把对应的废话删掉。
- **专业原理**：使用消融协议（ablation protocol）检验每条散文规则是否真有必要，避免“规则越写越长、AI 越记不住”。
- **使用方式**：仅由用户主动输入 `/no-prose` 触发。
- **预期结果与限制**：产出可机械化替换项与待删散文清单。

### 4. `improve-codebase-architecture`
- **基本认知**：全仓架构深化机会扫描技能（`modules/retro-and-high-ambition/skills/improve-codebase-architecture/SKILL.md`，附属：`HTML-REPORT.md`）。状态：`enabled-user-only`（**仅用户显式 `/improve-codebase-architecture` 调用**）。
- **通俗解释**：给整个老代码库做一次“全景建筑体检”，生成可视化 HTML 报告，挑出最值得重构的地方再陪你逐项讨论。
- **专业原理**：扫描跨模块浅抽象、紧耦合与难测区域，输出交互式 HTML 架构报告；按 `eng-flow` 规定，仅作里程碑还债使用，绝不作为日常 PR 税。
- **使用方式**：仅用户显式输入 `/improve-codebase-architecture`。

### 5. `perf-100x`
- **基本认知**：极限性能优化独立专项技能（`modules/retro-and-high-ambition/skills/perf-100x/SKILL.md`）。状态：`enabled-user-only`（**仅用户显式 `/perf-100x` 调用**）。
- **通俗解释**：不满足于“快一点”，而是专门攻关十倍/百倍级性能瓶颈的专项模式。
- **专业原理**：走独立实证优化循环（剖析热点 → 架构/算法级提速 → 配合 `benchmark-checklist` 7 项核查）；若范围扩大成跨模块重写再升级 L 级。
- **使用方式**：用户明确提出高目标性能优化并调用 `/perf-100x`。

### 6. `cut-half`
- **基本认知**：激进减半瘦身重构技能（`modules/retro-and-high-ambition/skills/cut-half/SKILL.md`）。状态：`enabled-user-only`（**仅用户显式 `/cut-half` 调用**）。
- **通俗解释**：大刀阔斧删死代码、删多余包装层，目标把臃肿模块砍掉一半，同时用测试证明对外功能一丝不差。
- **专业原理**：识别并删除死代码、转发垫片（forwarding shims）与冗余胶水层，附带零回归证明。
- **使用方式**：仅用户显式调用 `/cut-half`。

### 7. `prove-invariants`
- **基本认知**：核心不变量形式化/属性证明技能（`modules/retro-and-high-ambition/skills/prove-invariants/SKILL.md`）。状态：`enabled-user-only`（**仅用户显式 `/prove-invariants` 调用**）。
- **通俗解释**：找出系统“绝对不能被打破的底线（比如账目守恒、状态机绝不死锁）”，用大量随机对抗输入去撞它，证明底线牢不可破。
- **专业原理**：提取系统不变量（invariants），编写属性测试（property-based tests）或状态机模型校验。
- **使用方式**：仅用户显式调用 `/prove-invariants`。

### 8. `harden-tests`
- **基本认知**：测试体系加固与故障注入技能（`modules/retro-and-high-ambition/skills/harden-tests/SKILL.md`）。状态：`enabled-user-only`（**仅用户显式 `/harden-tests` 调用**）。
- **通俗解释**：把历史踩过的坑全变成“防复发陷阱测试”，撤掉容易撒谎的假模拟（fragile mocks），故意断网/报错来测系统能不能安全恢复。
- **专业原理**：将历史 Bug 类型转化为属性测试、确定性边界测试与故障注入/幂等性验证。
- **使用方式**：仅用户显式调用 `/harden-tests`。

---

## 第二部分：技能工程独立工作线（`skill-engineering`，3 个）

> **核心原则**：在 `eng-flow` 中，开发或改造 Agent Skill **不走普通代码的 S/M/L 线**，而是走专门的技能工程线，强制实行 **作者 ≠ 审计员（`Author != Auditor`）** 与 **评审 ≠ 实证评测（`Review != Eval`）**，防止“自己写自己夸”。

### 9. `skill-engineering`
- **基本认知**：Agent Skill 全生命周期总编排技能（`modules/skill-engineering/skills/skill-engineering/SKILL.md`，附属：`references/evaluation-protocol.md`、`references/quality-gates.md`；配套编排器：`workflows/skill_eval_workflow.py`）。状态：`enabled-active`。
- **通俗解释**：制造一个高质量“新技能”的完整生产线——先测没装技能时 AI 的原始水平（基线），再造技能，再请独立质检员打分和盲测对比，全部达标才允许发布。
- **专业原理**：串联 P1~P7 阶段，协调 `skill-creator`（编写）与 `skill-optimizer`（独立审计与 A/B 盲测），并调用 `modules/skill-engineering/scripts/` 下的 7 个确定性校验与评分脚本，最终产出符合 `contracts/schemas/skill-eval-pipeline.schema.json` 的发布门禁报告供 `execution-gate` 校验。
- **使用方式**：新建、全面审计或正式发布 Agent Skill 时自动触发或 `/skill-engineering`。
- **预期结果与限制**：发布质量门禁为 Fail-Closed，未过门槛禁止持久化发布。

### 10. `skill-creator`
- **基本认知**：技能设计、编写与定向修复技能（`modules/skill-engineering/skills/skill-creator/SKILL.md`，附属：`references/schemas.md`、`references/tdd-baseline.md`）。状态：`enabled-active`。
- **通俗解释**：专门负责“把你的重复操作习惯写成一份标准技能文件（`SKILL.md`）”的作者。
- **专业原理**：建立无技能基线（TDD baseline）、起草 `SKILL.md` 与附带脚本/参考文档、根据 `skill-optimizer` 的评测反馈做定向修补，并可用 `package_skill.py` 打包。
- **使用方式**：当你说“把这个重复流程沉淀成一个自动触发的技能”或根据审计结果改写技能时触发。**不用于独立打分审计**（那由 `skill-optimizer` 负责）。

### 11. `skill-optimizer`
- **基本认知**：技能独立审计、评分与 A/B 实证评测技能（`modules/skill-engineering/skills/skill-optimizer/SKILL.md`，附属：`references/comparator.md`、`grader.md`、`config.json`、`rubrics/content.json`、`rubrics/description.json`）。状态：`enabled-active`。
- **通俗解释**：专门给技能做“独立质检和盲测考试”的裁判——既检查说明书写得好不好、触发准不准，又让装了技能和没装技能的 AI 做同一组真实题目，匿名打分看是不是真的变强了。
- **专业原理**：结合静态 Rubric 评分（`validate_skill.py` + `score_review.py`）与双盲 A/B 实证评测（`adapt_comparator.py` + `aggregate_benchmark.py` + `evaluate_quality_gates.py`），输出可复现的统计结论。
- **使用方式**：审核现有技能质量、排查触发不准或运行 A/B 评测时触发。不用于从零编写新技能。
