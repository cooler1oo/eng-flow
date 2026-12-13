# 组件百科：构建与验证技能（`build-and-verify`，12 个）

> **所属模块**：`modules/build-and-verify/skills/`（归属 `eng-flow` 插件，`code-review` 等编排与清单均已对齐跨项目插件根寻址）  
> **整体职责**：负责“设计锁定 → 编码实现 → 故障诊断 → 影响面验证 → 代码评审 → 换窗交接 → 提交 PR”的完整工程交付闭环。

---

## 1. `architect`

- **基本认知**：跨模块结构设计与接口契约锁定技能（`modules/build-and-verify/skills/architect/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：动工前先把两套不同的“结构草图”摆在桌上对比利弊，选定更好的一套并把接口形状钉死，防止写到一半推倒重来。
- **专业原理**：追踪改动涉及的所有系统边界，对比至少两种不同的结构设计（数据结构、类型、函数签名、模块分层），锁定胜出契约后再进入编码；不直接写业务实现代码。
- **使用方式**：跨模块改动或不确定接口怎么设计时输入 `/architect`，或由 `eng-flow` M/L 级自动触发。
- **预期结果与限制**：产出清晰的数据结构与接口契约；不做全仓历史债务扫描（那是 `improve-codebase-architecture`）。
- **示例**（静态核查）：“用 `/architect` 对比把文档校验挂进 `gate_core.py` 还是独立 Hook 的两种方案”。

---

## 2. `codebase-design`

- **基本认知**：深模块设计共享词表与指导技能（`modules/build-and-verify/skills/codebase-design/SKILL.md`，附属：`DEEPENING.md`、`DESIGN-IT-TWICE.md`）。状态：`enabled-active`。
- **通俗解释**：教你怎么把代码模块设计成“外面按钮极少、里面功能很深”的顺手工具，而不是“外面暴露五十个按钮、里面只有三行代码”的浅模块。
- **专业原理**：引入 John Ousterhout 的“深模块（Deep Modules）”设计词汇（如接缝 seam、信息隐藏、设计两次 Design It Twice），帮助提升代码可测试性与 AI 可导航性。
- **使用方式**：设计或重构模块边界时调用 `/codebase-design`。
- **预期结果与限制**：提供重构边界建议和深模块评估，不替代 `implement` 编码。
- **示例**（静态核查）：“按 `codebase-design` 评估 `scripts/docs_governance.py` 的接口接缝是否足够深”。

---

## 3. `prototype`

- **基本认知**：一次性快速原型验证技能（`modules/build-and-verify/skills/prototype/SKILL.md`，附属：`LOGIC.md`、`UI.md`）。状态：`enabled-active`。
- **通俗解释**：拿硬纸板快速搭个“样品模型”试一下手感或逻辑对不对，试完就扔，不往正式代码库里留垃圾。
- **专业原理**：用于解决技术路线分叉或 UI/状态机手感不确定的实证实验；明确标记为 throwaway（可丢弃），验证假设后必须清理或按正式标准重写。
- **使用方式**：遇到技术路线二选一拿不准时，输入 `/prototype` 或由 `eng-flow` 设计阶段触发。
- **预期结果与限制**：产出可运行的小实验与结论；严禁把临时原型直接当生产代码合入 `main`。
- **示例**（静态核查）：“用 `/prototype` 验证 Antigravity `Stop` 钩子返回 `decision: continue` 时的真实阻断行为”。

---

## 4. `tdd`

- **基本认知**：测试驱动开发技能（`modules/build-and-verify/skills/tdd/SKILL.md`，附属：`mocking.md`、`tests.md`）。状态：`enabled-active`。
- **通俗解释**：先写一道“考卷（失败的测试）”，再写“答案（业务代码）”让考卷及格，最后把答案写整洁——这就是“红 → 绿 → 重构（Red-Green-Refactor）”。
- **专业原理**：强制先写最小失败测试证明缺陷或新需求存在，再写最小实现使其变绿，优先用真实边界测试而非脆弱的 Mock（详见 `mocking.md`），并与 `execution-gate` 的实证验证状态机天然契合。
- **使用方式**：开发新功能或修 Bug 时自动由 `eng-flow` / `implement` 调用，或手动 `/tdd`。
- **预期结果与限制**：每个行为改动都伴随可复现的自动化测试；严禁为了绿灯删改或弱化已有断言。
- **示例**（静态核查）：“用 `/tdd` 为 `docs_governance.py` 补齐 6 种阻断与放行场景测试”。

---

## 5. `implement`

- **基本认知**：单工单/单分支完整实施技能（`modules/build-and-verify/skills/implement/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：M 级任务的“施工总包队长”——拿到一个明确任务后，自己按顺序走完“锁接口 → 先写测试再编码 → 跑真实检查 → 评估影响面 → 代码评审”全套工序。
- **专业原理**：串联 `architect`、`tdd`、实证验证、`blast-radius` 与 `code-review`，并受 `execution-gate` 的 **2 次连续失败熔断器**约束（连错两次强制停下来查底层前提）。
- **使用方式**：单分支可完成的明确任务，输入 `/implement` 或由 `eng-flow` M 级构建阶段调用。多工单并行请用 `implement-spec`。
- **预期结果与限制**：在独立分支交付经过测试和自审的干净代码。
- **示例**（静态核查）：“按这份方案执行 `/implement`”。

---

## 6. `implement-spec`

- **基本认知**：多工单规格书并行实施编排技能（`modules/build-and-verify/skills/implement-spec/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：L 级大工程的“多班组并行工地总控”——根据工单依赖图，把互不干扰的工单派给多个独立分身（子代理）在各自的隔离工作副本（git worktree）里同时干活，再由合并代理汇总验收。
- **专业原理**：沿依赖前沿（blocking frontier）并行派发 implementer 子代理（`workspace="branch"` 或 worktree），完成后由 merger 子代理合入集成分支，最后统一跑全量实证门禁。
- **使用方式**：已通过 `to-spec` → `to-tickets` 产出一组工单后，输入 `/implement-spec` 或由 `eng-flow` L 级构建阶段启动。
- **预期结果与限制**：要求工单边界清晰；单任务不要杀鸡用牛刀，用 `implement` 即可。
- **示例**（静态核查）：“按 `docs/specs/...` 拆出的 6 张工单启动 `/implement-spec`”。

---

## 7. `diagnosing-bugs`

- **基本认知**：疑难 Bug 与性能退化根因诊断循环技能（`modules/build-and-verify/skills/diagnosing-bugs/SKILL.md`，附属：`scripts/hitl-loop.template.sh`）。状态：`enabled-active`。
- **通俗解释**：像医生看病一样“先复现症状 → 列假设 → 做化验排除 → 找到真病因再开药”，拒绝盲目猜着改代码。
- **专业原理**：建立“最小复现 → 假设证伪 → 定位根因 → 写回归测试 → 验证修复”的闭环；必要时提供人机协作复现循环脚本模板（`hitl-loop.template.sh`）。
- **使用方式**：报错、行为异常、测试失败或变慢时输入 `/diagnosing-bugs` 或直接说“排查这个报错”。
- **预期结果与限制**：必须拿到复现证据与根因解释后才能动手改代码。
- **示例**（静态核查）：“`scripts/related_tests.py` 在 Windows 下选出 0 个测试，用 `/diagnosing-bugs` 查根因”。

---

## 8. `blast-radius`

- **基本认知**：改动影响面（爆炸半径）评估与实证技能（`modules/build-and-verify/skills/blast-radius/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：改完一处代码后，顺藤摸瓜查清楚“还有哪些别人没改但依赖这里的地方会被震碎”，并用真实运行证明它们没坏。
- **专业原理**：超越 `git diff` 表面，追踪传递调用者、数据线格式（wire formats）、生命周期顺序与配置文件影响，运行真实代码证明核心安全不变量仍成立。
- **使用方式**：提 PR 或合并前输入 `/blast-radius`，或由 `eng-flow` S/M/L 验证阶段自动执行。
- **预期结果与限制**：输出影响面清单与实测通过证据；不做编码风格评审（那是 `code-review`）。
- **示例**（静态核查）：“我改了 `gate_core.py` 的 `cmd_stop`，跑一次 `/blast-radius` 验证所有已有钩子测试”。

---

## 9. `benchmark-checklist`

- **基本认知**：性能基准测试 7 项实证核查技能（`modules/build-and-verify/skills/benchmark-checklist/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：防止“自欺欺人的跑分”——在宣称“提速了 X 倍”之前，强制过 7 道科学体检，确认不是因为缓存作弊、报错跳过或样本太小。
- **专业原理**：核查 7 项指标：瓶颈限制器、生产级调优、物理极限、错误校验、交替可重复性、端到端真实收益、证明工作确实被执行。
- **使用方式**：汇报性能提升或对比运行时方案前调用 `/benchmark-checklist`。写性能优化代码本身请用 `/perf-100x`。
- **预期结果与限制**：7 项未全部有数据支撑前，不允许宣称性能提升。
- **示例**（静态核查）：“对比新旧扫描脚本耗时前，用 `/benchmark-checklist` 核查测试方法”。

---

## 10. `code-review`

- **基本认知**：双轴代码评审技能（`modules/build-and-verify/skills/code-review/SKILL.md`，附属：`references/smell-baseline.md`；配套编排器：`workflows/code_review_workflow.py`）。状态：`enabled-active`。
- **通俗解释**：请两位互不串通的审稿人同时审你的代码——一位盯“代码安不安全、规范不规范（Standards）”，另一位盯“有没有按需求做完整（Spec）”。
- **专业原理**：以固定基点（commit / branch / merge-base）为参照，并行执行 Standards 轴（含仓库标准、Fowler 代码坏味道基线及自动挂载的 `contracts/checklists/security.md`）与 Spec 轴评审；仅 P0/P1 严重问题阻断合并，结果受 `contracts/schemas/code-review-report.schema.json` 强校验。
- **使用方式**：分支开发完成后输入 `/code-review` 或由 `eng-flow` 验证阶段自动触发。
- **预期结果与限制**：产出按 P0/P1/P2 分级的评审报告；P0/P1 必须在当前分支就地修复。
- **示例**（静态核查）：“对当前分支相对 `main` 的全部改动执行 `/code-review`”。

---

## 11. `handoff`

- **基本认知**：跨会话干净交接单生成技能（`modules/build-and-verify/skills/handoff/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：对话太长快记不住事、或者大阶段刚结束要换新窗口时，帮你写一份“脱敏交接备忘录”，让新窗口的 AI 一秒接棒。
- **专业原理**：提炼已完成事实、分支与提交点、未完事项、关键约束和下一步精确入口，并自动剥离敏感凭据与冗余过程日志。
- **使用方式**：阶段边界或上下文快满时输入 `/handoff`（`eng-flow` 规定不得压制必要的阶段交接）。
- **预期结果与限制**：生成简洁、隐私安全的交接文档或消息。
- **示例**（静态核查）：“设计阶段已完成，运行 `/handoff` 准备切新会话实施”。

---

## 12. `pr`

- **基本认知**：实证驱动的 Pull Request 描述生成技能（`modules/build-and-verify/skills/pr/SKILL.md`）。状态：`enabled-active`。
- **通俗解释**：帮你写一份审核人一眼能看懂的“合并申请书”，里面不光说改了啥，还要贴出改前改后的真实测试证据，以及最可能出风险的合并注意点。
- **专业原理**：强制结构包含 `Summary`（摘要）、`Before/After Evidence`（改前改后实证）和 `Merge Danger`（合并风险点），杜绝空泛的“优化了代码”。
- **使用方式**：准备提 PR 或更新 PR 说明时输入 `/pr`。
- **预期结果与限制**：仅负责撰写或更新 PR 内容，不替代 `code-review`。
- **示例**（静态核查）：“分支测试全绿了，运行 `/pr` 生成本次 PR 描述”。
