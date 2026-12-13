# 完整组件资产清单与全局索引

> **证据基线**：本清单与机读登记表 [registry.json](registry.json) 一一对应，并受 `scripts/docs_governance.py --check-consistency` 自动化核验。  
> **状态图例**：
> - `enabled-active`：已安装、已启用、可自动或手动调用
> - `enabled-user-only`：已安装、已启用，但标注 `disable-model-invocation: true`（仅使用者显式 `/命令` 调用，模型不会擅自触发）
> - `enabled-lazy`：已配置为懒加载（按需经 `call_mcp_tool` 激活）
> - `enabled-builtin-sidecar`：平台内置/Sidecar 机制启用
> **验证图例**：`runtime-verified`（有实际运行证据）、`static-verified`（已核对真实源码/配置，尚未单独实跑）。

---

## 一、快速分类统计

| 组件大类 | 数量 | 详细百科位置 |
|---|---:|---|
| 1. `eng-flow` 工作流核心技能 (`workflow-core`) | 10 | [skills-workflow-core.md](components/skills-workflow-core.md) |
| 2. `eng-flow` 构建与验证技能 (`build-and-verify`) | 12 | [skills-build-and-verify.md](components/skills-build-and-verify.md) |
| 3. `eng-flow` 复盘、高目标与技能工程 (`retro-and-high-ambition` + `skill-engineering`) | 11 | [skills-retro-and-skill-eng.md](components/skills-retro-and-skill-eng.md) |
| 4. `eng-flow` 实用工具、Ponytail 与质量闸 (`utilities` + `ponytail` + `execution-gate`) | 13 | [skills-utilities-ponytail-gate.md](components/skills-utilities-ponytail-gate.md) |
| 5. 本机全局与 Agent 散装技能 (`~/.gemini/config/skills` + `~/.agents/skills`) | 9 | [skills-global-and-builtin.md](components/skills-global-and-builtin.md) |
| 6. 运行时 Hooks 与项目级 Git Hooks | 4 | [hooks-and-gates.md](components/hooks-and-gates.md) |
| 7. 原生编排器 (`workflows/`) 与子代理 (`Subagents`) | 7 | [agents-and-workflows.md](components/agents-and-workflows.md) |
| 8. 已启用插件、活跃 Rules 与 MCP Servers | 15 | [mcp-rules-and-plugins.md](components/mcp-rules-and-plugins.md) |
| 9. 仓库/模块脚本、专家契约清单与 GitHub CI 流水线 | 31 | [scripts-contracts-and-ci.md](components/scripts-contracts-and-ci.md) |
| **合计（核心纳管组件）** | **112** | **100% 覆盖** |
| *边界外参考：Antigravity 平台内置通用技能* | *17* | *[skills-global-and-builtin.md](components/skills-global-and-builtin.md#三antigravity-内置技能边界说明)* |

---

## 二、全量组件资产总表

### 2.1 `eng-flow` Skills（46 个，来源：`modules/*/skills/*/SKILL.md`）

| 组件名 | 所属模块 | 真实路径 | 状态 | 调用方式 | 验证状态 | 百科链接 |
|---|---|---|---|---|---|---|
| `eng-flow` | workflow-core | `modules/workflow-core/skills/eng-flow/SKILL.md` | `enabled-active` | 自动触发或 `/eng-flow` | `static-verified` | [查看](components/skills-workflow-core.md#1-eng-flow) |
| `in-your-own-words` | workflow-core | `modules/workflow-core/skills/in-your-own-words/SKILL.md` | `enabled-active` | 自动触发或 `/in-your-own-words` | `static-verified` | [查看](components/skills-workflow-core.md#2-in-your-own-words) |
| `reframe` | workflow-core | `modules/workflow-core/skills/reframe/SKILL.md` | `enabled-active` | 自动触发或 `/reframe` | `static-verified` | [查看](components/skills-workflow-core.md#3-reframe) |
| `sharpen` | workflow-core | `modules/workflow-core/skills/sharpen/SKILL.md` | `enabled-active` | 自动触发或 `/sharpen` | `static-verified` | [查看](components/skills-workflow-core.md#4-sharpen) |
| `grill-with-docs` | workflow-core | `modules/workflow-core/skills/grill-with-docs/SKILL.md` | `enabled-active` | 自动触发或 `/grill-with-docs` | `static-verified` | [查看](components/skills-workflow-core.md#5-grill-with-docs) |
| `grilling` | workflow-core | `modules/workflow-core/skills/grilling/SKILL.md` | `enabled-active` | 自动触发或 `/grilling` | `static-verified` | [查看](components/skills-workflow-core.md#6-grilling) |
| `domain-modeling` | workflow-core | `modules/workflow-core/skills/domain-modeling/SKILL.md` | `enabled-active` | 自动触发或 `/domain-modeling` | `static-verified` | [查看](components/skills-workflow-core.md#7-domain-modeling) |
| `wayfinder` | workflow-core | `modules/workflow-core/skills/wayfinder/SKILL.md` | `enabled-active` | 自动触发或 `/wayfinder` | `static-verified` | [查看](components/skills-workflow-core.md#8-wayfinder) |
| `to-spec` | workflow-core | `modules/workflow-core/skills/to-spec/SKILL.md` | `enabled-active` | 自动触发或 `/to-spec` | `static-verified` | [查看](components/skills-workflow-core.md#9-to-spec) |
| `to-tickets` | workflow-core | `modules/workflow-core/skills/to-tickets/SKILL.md` | `enabled-active` | 自动触发或 `/to-tickets` | `static-verified` | [查看](components/skills-workflow-core.md#10-to-tickets) |
| `architect` | build-and-verify | `modules/build-and-verify/skills/architect/SKILL.md` | `enabled-active` | 自动触发或 `/architect` | `static-verified` | [查看](components/skills-build-and-verify.md#1-architect) |
| `codebase-design` | build-and-verify | `modules/build-and-verify/skills/codebase-design/SKILL.md` | `enabled-active` | 自动触发或 `/codebase-design` | `static-verified` | [查看](components/skills-build-and-verify.md#2-codebase-design) |
| `prototype` | build-and-verify | `modules/build-and-verify/skills/prototype/SKILL.md` | `enabled-active` | 自动触发或 `/prototype` | `static-verified` | [查看](components/skills-build-and-verify.md#3-prototype) |
| `tdd` | build-and-verify | `modules/build-and-verify/skills/tdd/SKILL.md` | `enabled-active` | 自动触发或 `/tdd` | `static-verified` | [查看](components/skills-build-and-verify.md#4-tdd) |
| `implement` | build-and-verify | `modules/build-and-verify/skills/implement/SKILL.md` | `enabled-active` | 自动触发或 `/implement` | `static-verified` | [查看](components/skills-build-and-verify.md#5-implement) |
| `implement-spec` | build-and-verify | `modules/build-and-verify/skills/implement-spec/SKILL.md` | `enabled-active` | 自动触发或 `/implement-spec` | `static-verified` | [查看](components/skills-build-and-verify.md#6-implement-spec) |
| `diagnosing-bugs` | build-and-verify | `modules/build-and-verify/skills/diagnosing-bugs/SKILL.md` | `enabled-active` | 自动触发或 `/diagnosing-bugs` | `static-verified` | [查看](components/skills-build-and-verify.md#7-diagnosing-bugs) |
| `blast-radius` | build-and-verify | `modules/build-and-verify/skills/blast-radius/SKILL.md` | `enabled-active` | 自动触发或 `/blast-radius` | `static-verified` | [查看](components/skills-build-and-verify.md#8-blast-radius) |
| `benchmark-checklist` | build-and-verify | `modules/build-and-verify/skills/benchmark-checklist/SKILL.md` | `enabled-active` | 自动触发或 `/benchmark-checklist` | `static-verified` | [查看](components/skills-build-and-verify.md#9-benchmark-checklist) |
| `code-review` | build-and-verify | `modules/build-and-verify/skills/code-review/SKILL.md` | `enabled-active` | 自动触发或 `/code-review` | `static-verified` | [查看](components/skills-build-and-verify.md#10-code-review) |
| `handoff` | build-and-verify | `modules/build-and-verify/skills/handoff/SKILL.md` | `enabled-active` | 自动触发或 `/handoff` | `static-verified` | [查看](components/skills-build-and-verify.md#11-handoff) |
| `pr` | build-and-verify | `modules/build-and-verify/skills/pr/SKILL.md` | `enabled-active` | 自动触发或 `/pr` | `static-verified` | [查看](components/skills-build-and-verify.md#12-pr) |
| `retro` | retro-and-high-ambition | `modules/retro-and-high-ambition/skills/retro/SKILL.md` | `enabled-active` | 自动触发或 `/retro` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#1-retro) |
| `writing-for-agents` | retro-and-high-ambition | `modules/retro-and-high-ambition/skills/writing-for-agents/SKILL.md` | `enabled-active` | 自动触发或 `/writing-for-agents` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#2-writing-for-agents) |
| `no-prose` | retro-and-high-ambition | `modules/retro-and-high-ambition/skills/no-prose/SKILL.md` | `enabled-user-only` | 仅 `/no-prose` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#3-no-prose) |
| `improve-codebase-architecture` | retro-and-high-ambition | `modules/retro-and-high-ambition/skills/improve-codebase-architecture/SKILL.md` | `enabled-user-only` | 仅 `/improve-codebase-architecture` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#4-improve-codebase-architecture) |
| `perf-100x` | retro-and-high-ambition | `modules/retro-and-high-ambition/skills/perf-100x/SKILL.md` | `enabled-user-only` | 仅 `/perf-100x` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#5-perf-100x) |
| `cut-half` | retro-and-high-ambition | `modules/retro-and-high-ambition/skills/cut-half/SKILL.md` | `enabled-user-only` | 仅 `/cut-half` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#6-cut-half) |
| `prove-invariants` | retro-and-high-ambition | `modules/retro-and-high-ambition/skills/prove-invariants/SKILL.md` | `enabled-user-only` | 仅 `/prove-invariants` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#7-prove-invariants) |
| `harden-tests` | retro-and-high-ambition | `modules/retro-and-high-ambition/skills/harden-tests/SKILL.md` | `enabled-user-only` | 仅 `/harden-tests` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#8-harden-tests) |
| `skill-engineering` | skill-engineering | `modules/skill-engineering/skills/skill-engineering/SKILL.md` | `enabled-active` | 自动触发或 `/skill-engineering` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#9-skill-engineering) |
| `skill-creator` | skill-engineering | `modules/skill-engineering/skills/skill-creator/SKILL.md` | `enabled-active` | 自动触发或 `/skill-creator` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#10-skill-creator) |
| `skill-optimizer` | skill-engineering | `modules/skill-engineering/skills/skill-optimizer/SKILL.md` | `enabled-active` | 自动触发或 `/skill-optimizer` | `static-verified` | [查看](components/skills-retro-and-skill-eng.md#11-skill-optimizer) |
| `research` | utilities | `modules/utilities/skills/research/SKILL.md` | `enabled-active` | 自动触发或 `/research` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#1-research) |
| `grill-me` | utilities | `modules/utilities/skills/grill-me/SKILL.md` | `enabled-user-only` | 仅 `/grill-me` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#2-grill-me) |
| `setup-matt-pocock-skills` | utilities | `modules/utilities/skills/setup-matt-pocock-skills/SKILL.md` | `enabled-user-only` | 仅 `/setup-matt-pocock-skills` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#3-setup-matt-pocock-skills) |
| `teach` | utilities | `modules/utilities/skills/teach/SKILL.md` | `enabled-user-only` | 仅 `/teach` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#4-teach) |
| `to-questionnaire` | utilities | `modules/utilities/skills/to-questionnaire/SKILL.md` | `enabled-user-only` | 仅 `/to-questionnaire` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#5-to-questionnaire) |
| `triage` | utilities | `modules/utilities/skills/triage/SKILL.md` | `enabled-user-only` | 仅 `/triage` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#6-triage) |
| `wait-what` | utilities | `modules/utilities/skills/wait-what/SKILL.md` | `enabled-user-only` | 仅 `/wait-what` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#7-wait-what) |
| `wizard` | utilities | `modules/utilities/skills/wizard/SKILL.md` | `enabled-user-only` | 仅 `/wizard` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#8-wizard) |
| `ponytail` | ponytail | `modules/ponytail/skills/ponytail/SKILL.md` | `enabled-active` | 自动触发或 `/ponytail` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#9-ponytail) |
| `ponytail-audit` | ponytail | `modules/ponytail/skills/ponytail-audit/SKILL.md` | `enabled-user-only` | 仅 `/ponytail-audit` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#10-ponytail-audit) |
| `ponytail-debt` | ponytail | `modules/ponytail/skills/ponytail-debt/SKILL.md` | `enabled-user-only` | 仅 `/ponytail-debt` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#11-ponytail-debt) |
| `ponytail-review` | ponytail | `modules/ponytail/skills/ponytail-review/SKILL.md` | `enabled-user-only` | 仅 `/ponytail-review` | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#12-ponytail-review) |
| `project-checks` | execution-gate | `modules/execution-gate/skills/project-checks/SKILL.md` | `enabled-active` | 用户明确请求项目级质量闸时触发 | `static-verified` | [查看](components/skills-utilities-ponytail-gate.md#13-project-checks) |

### 2.2 本机全局与 Agent 散装 Skills（9 个）

| 组件名 | 来源位置 | 状态 | 调用方式 | 验证状态 | 百科链接 |
|---|---|---|---|---|---|
| `ai-era-ci` | `~/.gemini/config/skills/ai-era-ci/SKILL.md` | `enabled-active` | 自动触发或 `/ai-era-ci` | `static-verified` | [查看](components/skills-global-and-builtin.md) |
| `algorithmic-art` | `~/.gemini/config/skills/algorithmic-art/SKILL.md` | `enabled-active` | 自动触发或 `/algorithmic-art` | `static-verified` | [查看](components/skills-global-and-builtin.md) |
| `humanizer-zh` | `~/.gemini/config/skills/humanizer-zh/SKILL.md` | `enabled-active` | 自动触发或 `/humanizer-zh` | `static-verified` | [查看](components/skills-global-and-builtin.md) |
| `lucide-icons` | `~/.gemini/config/skills/lucide-icons/SKILL.md` | `enabled-active` | 自动触发或 `/lucide-icons` | `static-verified` | [查看](components/skills-global-and-builtin.md) |
| `mermaid-diagrams` | `~/.gemini/config/skills/mermaid-diagrams/SKILL.md` | `enabled-active` | 自动触发或 `/mermaid-diagrams` | `static-verified` | [查看](components/skills-global-and-builtin.md) |
| `ui-styling` | `~/.gemini/config/skills/ui-styling/SKILL.md` | `enabled-active` | 自动触发或 `/ui-styling` | `static-verified` | [查看](components/skills-global-and-builtin.md) |
| `ui-ux-pro-max` | `~/.gemini/config/skills/ui-ux-pro-max/SKILL.md` | `enabled-active` | 自动触发或 `/ui-ux-pro-max` | `static-verified` | [查看](components/skills-global-and-builtin.md) |
| `hindsight-coding-agent` | `~/.agents/skills/hindsight-coding-agent/SKILL.md` | `enabled-active` | 自动触发或 `/hindsight-coding-agent` | `static-verified` | [查看](components/skills-global-and-builtin.md) |
| `hindsight-coding-agent-setup` | `~/.agents/skills/hindsight-coding-agent-setup/SKILL.md` | `enabled-active` | 自动触发或 `/hindsight-coding-agent-setup` | `static-verified` | [查看](components/skills-global-and-builtin.md) |

### 2.3 Hooks、Agents、Workflows、Plugins、Rules、MCP Servers、Scripts、Contracts 与 CI

| 类别 | 组件名 | 真实来源 | 状态 | 验证状态 | 百科链接 |
|---|---|---|---|---|---|
| Hook | `execution-gate` | `hooks.json` (`modules/execution-gate/scripts/agate.py`) | `enabled-active` | `runtime-verified` | [查看](components/hooks-and-gates.md) |
| Hook | `ponytail-mode` | `hooks.json` (`modules/ponytail/scripts/antigravity-hook.js`) | `enabled-active` | `runtime-verified` | [查看](components/hooks-and-gates.md) |
| Hook | `agy-dart-lifecycle` | `~/.gemini/config/plugins/agy-dart/hooks.json` | `enabled-active` | `runtime-verified` | [查看](components/hooks-and-gates.md) |
| Hook | `pre-commit-git-hooks` | `.pre-commit-config.yaml` | `enabled-active` | `runtime-verified` | [查看](components/hooks-and-gates.md) |
| Workflow | `code_review_workflow` | `workflows/code_review_workflow.py` | `enabled-active` | `runtime-verified` | [查看](components/agents-and-workflows.md) |
| Workflow | `skill_eval_workflow` | `workflows/skill_eval_workflow.py` | `enabled-active` | `runtime-verified` | [查看](components/agents-and-workflows.md) |
| Agent | `self` / `research` / `browser` / `image-generator` / `user-advocate` | Antigravity 内置子代理 + `eng-flow` 宪章 | `enabled-active` | `static-verified` | [查看](components/agents-and-workflows.md) |
| Plugin | `eng-flow` / `agy-dart` / `antigravity-zh-prompt` / `user-preferences` / `obsidian-prism` / `swarm` | `~/.gemini/config/config.json` & `plugins/` | `enabled-active` / `enabled-builtin-sidecar` | `runtime-verified` | [查看](components/mcp-rules-and-plugins.md) |
| Rule | `workspace-AGENTS.md` + 3 份插件 `AGENTS.md` | `AGENTS.md` & `~/.gemini/config/plugins/*/rules/AGENTS.md` | `enabled-active` | `runtime-verified` | [查看](components/mcp-rules-and-plugins.md) |
| MCP | `agy-dart_fast` / `agy-dart_context` / `github` / `serena` / `markitdown` | `agy-dart` 插件 & `~/.gemini/config/mcp_config.json` | `enabled-active` / `enabled-lazy` | `runtime-verified` / `static-verified` | [查看](components/mcp-rules-and-plugins.md) |
| Script | 24 个可执行脚本（`scripts/` 4 + `tools/` 6 + `modules/*/scripts` 14） | 见 [registry.json](registry.json) 与专题百科 | `enabled-active` | `runtime-verified` / `static-verified` | [查看](components/scripts-contracts-and-ci.md) |
| Contract | 4 份专家清单 (`contracts/checklists/`) + 12 个 JSON Schema (`contracts/schemas/`) + `contracts/external-dependencies.json`（46 技能基线） | `contracts/` | `enabled-active` | `static-verified` | [查看](components/scripts-contracts-and-ci.md) |
| CI | `pr-fast.yml` / `main-full.yml` / `docs-governance.yml` | `.github/workflows/` | `enabled-active` | `runtime-verified` | [查看](components/scripts-contracts-and-ci.md) |
