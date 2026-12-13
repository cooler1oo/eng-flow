# 组件百科：实用工具、Ponytail 与项目质量闸（13 个）

> **涵盖模块**：`modules/utilities/skills/`（8 个） + `modules/ponytail/skills/`（4 个） + `modules/execution-gate/skills/`（1 个，`project-checks` 路径已对齐内化后的 `eng-flow` 插件目录）  
> **整体职责**：提供日常辅助工具（调研、教学、分诊、答疑）、防过度工程的精简代码约束层（Ponytail）以及项目级 Git 质量闸安装入口（`project-checks`）。

---

## 第一部分：实用工具集（`utilities`，8 个，精选自上游 `mattpocock-skills`）

### 1. `research`
- **基本认知**：一手权威资料深度调研与归档技能（`modules/utilities/skills/research/SKILL.md`）。状态：`enabled-active`（本模块唯一允许模型自动调用的技能）。
- **通俗解释**：派助手去翻官方文档和一手源码，帮你查清楚一个技术问题，并整理成一份留在仓库里的 Markdown 调研报告。
- **专业原理**：优先采信高可信度一手来源（官方文档、源码、RFC），拒绝二手传闻；同时被 `wayfinder` 用于执行后台调研工单。
- **使用方式**：需要查证 API 事实或技术方案对比时自动触发或 `/research`。

### 2. `grill-me`
- **基本认知**：用户主动触发的深度方案访谈技能（`modules/utilities/skills/grill-me/SKILL.md`）。状态：`enabled-user-only`（**仅 `/grill-me`**）。
- **通俗解释**：你想让 AI 对你的点子“刨根问底”时手动叫它出来，一题一题把所有决定聊透。
- **专业原理**：与 `workflow-core/grilling` 功能相似，但明确标为 `disable-model-invocation: true`，仅响应用户主动 `/grill-me`，作为其他技能描述中的显式对比边界。

### 3. `setup-matt-pocock-skills`
- **基本认知**：远程 Issue 跟踪器交互式初始化向导（`modules/utilities/skills/setup-matt-pocock-skills/SKILL.md`，附属 5 份模板：`domain.md`、`issue-tracker-github.md`、`issue-tracker-gitlab.md`、`issue-tracker-local.md`、`triage-labels.md`）。状态：`enabled-user-only`。
- **通俗解释**：帮仓库配置“工单要记在 GitHub、GitLab 还是本地文件夹里”的一次性引导向导。
- **使用方式**：仅在需要配置远程 Issue 跟踪器时手动 `/setup-matt-pocock-skills`；未配置时默认回退到本地 `.scratch/` 目录。

### 4. `teach`
- **基本认知**：面向学习者的互动式技术教学技能（`modules/utilities/skills/teach/SKILL.md`，附属 4 份格式模板：`GLOSSARY-FORMAT.md`、`LEARNING-RECORD-FORMAT.md`、`MISSION-FORMAT.md`、`RESOURCES-FORMAT.md`）。状态：`enabled-user-only`。
- **通俗解释**：把 AI 切换成“耐心的私人老师”，带学习目标、术语表、小任务和学习记录，一步步教会你一项新技能。
- **使用方式**：想系统学习某项知识时手动 `/teach`。

### 5. `to-questionnaire`
- **基本认知**：需求/决策问卷生成技能（`modules/utilities/skills/to-questionnaire/SKILL.md`）。状态：`enabled-user-only`。
- **通俗解释**：把当前未敲定的问题整理成一份条理清晰的书面问卷，方便你离线慢慢填或发给团队收集意见。
- **使用方式**：手动 `/to-questionnaire`。

### 6. `triage`
- **基本认知**：Issue / Bug 分诊归类技能（`modules/utilities/skills/triage/SKILL.md`，附属：`AGENT-BRIEF.md`、`OUT-OF-SCOPE.md`）。状态：`enabled-user-only`。
- **通俗解释**：面对一堆杂乱的问题单，帮你快速区分哪些是真 Bug、哪些超出范围、哪些优先级最高。
- **使用方式**：手动 `/triage`。

### 7. `wait-what`
- **基本认知**：困惑急停与大白话澄清技能（`modules/utilities/skills/wait-what/SKILL.md`）。状态：`enabled-user-only`。
- **通俗解释**：当你看到 AI 突然讲了一堆你听不懂的专业操作时，喊一声“等一下，你在干嘛（`/wait-what`）”，它会立刻停下来用最直白的话解释刚才发生了什么、为什么要这么做。
- **使用方式**：任何时候看不懂 AI 行为时，手动输入 `/wait-what`。

### 8. `wizard`
- **基本认知**：多步交互式命令行/流程向导生成技能（`modules/utilities/skills/wizard/SKILL.md`，附属：`template.sh`）。状态：`enabled-user-only`。
- **通俗解释**：帮你把复杂的手工配置步骤包装成“一步一步按提示走”的引导向导脚本。
- **使用方式**：手动 `/wizard`。

---

## 第二部分：Ponytail 精简约束层（`ponytail`，4 个）

> **协作优先级**：`eng-flow` 决定“做什么、按什么顺序做”；`ponytail` 负责在已定范围内做到“最小完整改动、绝不写多余抽象”。两者冲突时以 `eng-flow` 与安全/测试底线为准。

### 9. `ponytail`
- **基本认知**：极简资深开发模式主技能（`modules/ponytail/skills/ponytail/SKILL.md`，配合 `hooks.json` 的 `ponytail-mode` 钩子自动生效）。状态：`enabled-active`（默认 `full` 档位）。
- **通俗解释**：给 AI 装一个“防啰嗦、防过度设计”的紧箍咒——能用标准库解决就不引新包，能用最小改动搞定就不造多余包装层，并在每次回复末尾用一两行坦诚交代“跳过没查的东西”和“需要注意的风险”。
- **专业原理**：通过 `modules/ponytail/scripts/antigravity-hook.js` 在 `SessionStart` 和 `PreInvocation` 自动读取档位（`lite` / `full` / `ultra` / `off`）并注入约束；绝不以精简为名削弱安全校验、信任边界、错误处理、测试或用户明确要求的功能。
- **使用方式**：默认全会话开启（`full`）；输入 `/ponytail lite|full|ultra` 切档，说“normal mode”或 `/ponytail off` 关闭。

### 10. `ponytail-audit`
- **基本认知**：全仓极简质量与冗余审计技能（`modules/ponytail/skills/ponytail-audit/SKILL.md`）。状态：`enabled-user-only`（**仅 `/ponytail-audit`**）。
- **通俗解释**：给整个仓库做一次“去油体检”，按严重程度排好序：哪里有 Bug/安全隐患、哪里没测试、哪些多余代码该直接删或合并。

### 11. `ponytail-debt`
- **基本认知**：捷径技术债清单提取技能（`modules/ponytail/skills/ponytail-debt/SKILL.md`）。状态：`enabled-user-only`（**仅 `/ponytail-debt`**）。
- **通俗解释**：把代码里所有标了 `shortcut:` 注释的“临时折中方案”一键汇总成一张账单（只读报告，不改代码），方便以后挑时间还债。

### 12. `ponytail-review`
- **基本认知**：代码评审后的二次精简复核技能（`modules/ponytail/skills/ponytail-review/SKILL.md`）。状态：`enabled-user-only`（**仅 `/ponytail-review`**）。
- **通俗解释**：在常规 `code-review` 之后再过一遍筛子，专门抓“虽然能跑但其实没必要写”的过度工程代码。

---

## 第三部分：项目级质量闸入口（`execution-gate`，1 个）

### 13. `project-checks`
- **基本认知**：项目级本地 Git 质量闸安装与巡检技能（`modules/execution-gate/skills/project-checks/SKILL.md`，底层执行脚本：`modules/execution-gate/checks/run.py`）。状态：`enabled-active`（**仅在用户明确要求时触发**）。
- **通俗解释**：给某个代码仓库装上一套“本地提交安检系统”——每次 `git commit` 和 `git push` 时自动查代码格式、架构分层有没有越界、提交信息规不规范、设计文档有没有写复用调研。
- **专业原理**：将根目录单一事实源 `tools/eng_checks/`、`tools/doc_checks/` 与 `modules/execution-gate/checks/template/` 中的配置模板（`.pre-commit-config.yaml`、`layer_rules.toml`）安装到目标仓库（默认保护目标仓库已有配置不覆盖，传 `--force` 才强制覆写），并记录签字状态到 `adopted.json`；安装后，`execution-gate` 的 `Stop` 钩子也会监督这些规则没有被删缺。
- **使用方式**：明确说“给这个项目装 checks / 跑架构边界 / 跑文档复用调研”。平时不会因为项目里有 Git 或 Python 就擅自触发。
- **真实示例**（已验证）：本仓库 `cooler1oo/automatic-work` 已通过 `python modules/execution-gate/checks/run.py --install` 完成签字接入。
