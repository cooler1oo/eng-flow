# Harness 知识基准版本历史与用户变更摘要

> **维护规则**：每次涉及工作流、技能、钩子、编排器、脚本或 CI 的变更，必须在顶部新增一条「面向使用者的变更摘要」（由 `scripts/docs_governance.py` 强制校验）。技术提交明细仍以 Git 历史为准，本文件面向使用者用大白话讲清“变了啥、对我有什么影响”。

---

## [v1.2.4] - 2026-12-13 — 文档治理精准化与注册表瘦身（Candidate 5）+ `ponytail` 死代码清理与加固（Candidate 6）

### 面向使用者的变更摘要
- **本次发生了什么变化？**
  1. **清理 `ponytail` 约 421 行非 Antigravity 死代码并加固运行时**：删除全仓零调用的 `modules/ponytail/scripts/ponytail-runtime.js`（184 行）；将 `ponytail-config.js` 从 327 行精简至 89 行（仅保留 Antigravity 真实使用的配置解析与规范化函数，彻底移除 Claude/Qoder/Pi 与 PowerShell ACL 死代码）；修复 `antigravity-hook.js` 并发写状态竞态（改用带 `pid`+随机后缀的唯一临时文件原子替换）、调整档位优先级为 `PONYTAIL_MODE`（环境覆盖）> `ponytail-state.json` > 默认档位，并修复 `off` 文案拼写错误与 `ponytail-instructions.js` 残留注释。
  2. **升级 `scripts/docs_governance.py` 匹配精度与自动发现闭环**：组件名文档核验从裸子串 `name in doc` 升级为词边界正则 `_is_component_documented()`（短名如 `pr` 删文档后不再被 `project`/`print` 误判放行）；自动发现范围扩展覆盖 `modules/*/scripts/*.{py,js}`、`modules/execution-gate/checks/*.py`、`tools/`、`workflows/entrypoints/*.workflow`、`contracts/*.json` 与 `rules/AGENTS.md`，并更新顶部 docstring 反映 `pre-commit` + CI 双层架构。
  3. **瘦身 `docs/harness/registry.json` 分离本机私有叠加层**：将 27 条仅存在特定本机的外部组件（`~` / `harness-builtin:`）从强校验 `components` 拆至独立参考字段 `external_overlay_reference`，补齐 `code_review.workflow`、`skill_eval.workflow`、`external-dependencies.json` 3 项真实资产登记，并移除已删的 `ponytail-runtime.js`。
- **为什么变化？**
  落实 `/improve-codebase-architecture` 全仓实战审查的最后两项候选项（Candidate 5 + Candidate 6），完成全部 6 个架构深化候选的闭环。
- **哪些组件受到影响？**
  - `ponytail` 运行时：`modules/ponytail/scripts/ponytail-runtime.js`（已删）、`modules/ponytail/scripts/{ponytail-config,ponytail-instructions,antigravity-hook}.js`。
  - 治理与注册表：`scripts/docs_governance.py`、`docs/harness/registry.json`、`docs/harness/components/{scripts-contracts-and-ci,mcp-rules-and-plugins}.md`、`docs/harness/CHANGELOG.md`。
  - 测试：`tests/test_ponytail_hook.py`、`tests/test_docs_governance.py`、`tests/test_related_tests.py`。
- **原有操作方式是否发生变化？**
  `/ponytail` 命令用法不变，新增支持通过环境变量 `PONYTAIL_MODE` 临时强制覆盖已持久化的档位；公开仓库的文档治理注册表更纯净、短名检测更严谨。

---

## [v1.2.3] - 2026-12-13 — 测试架构重切 `seam` 提速、修复 `test_hooks.py` 目标漂移与补齐 `ponytail` 运行时测试（Candidate 4）

### 面向使用者的变更摘要
- **本次发生了什么变化？**
  1. **打破“子进程风暴”显著提速**：`tests/test_eng_flow_contracts.py` 将 46 个 `SKILL.md` 校验改为进程内直调 `validate_skill_dir()`（保留 1 条真实 CLI 子进程冒烟）；`modules/execution-gate/scripts/agate.py` 拆出 `_handle_*` 并暴露隔离进程内调度 `seam` `dispatch_event()`，将 `test_hard_gates_v1.py`、`test_verify_state_machine.py`、`test_inv_rule.py`、`test_path_guard.py` 4 套大规模规则/状态机测试切至进程内调度（保留 `test_agate.py`、`test_hooks.py` 与多进程并发锁的真实子进程验证）。全仓测试在新增 6 条 Node.js 与跨目录用例后仍从 **91.47s** 降至 **57.26s**（PR 快测集 `203 passed` 仅 **42.62s**）。
  2. **修复 `test_hooks.py` 测错目标并清理废弃嵌套清单**：删除早已不再打包的 `modules/execution-gate/{hooks.json,plugin.json}`，将 `test_hooks.py` 改指根目录真正的 `hooks.json`（同时覆盖 `execution-gate` Python 钩子与 `ponytail-mode` Node 钩子）和 `plugin.json`（含 `rules/AGENTS.md` 与 `skills` 目录核验）。
  3. **补齐 `ponytail` 真实 Node.js 运行时测试与跨目录双钩子冒烟**：新增 `tests/test_ponytail_hook.py`（6 条真实 `node` 测试，使用隔离 `PLUGIN_DATA` 覆盖 `SessionStart`、`/ponytail lite|full|ultra|off` 切换持久化、`/ponytail` 查询、普通对话不重复注入、坏 JSON fail-open，以及把插件安装到临时目录后对外部业务项目运行双钩子的 Cross-CWD 冒烟），并接入 `scripts/related_tests.py` 映射。
  4. **理顺 `@pytest.mark.slow` 慢测试分级**：删除 `<1ms` 空占位示例 `tests/test_slow_example.py`，将真正耗时的多语言完整 Git + `pre-commit` 集成测试 `modules/execution-gate/tests/test_e2e_multilang.py` 标为 `pytestmark = pytest.mark.slow`（PR 快测跳过，合入 `main` 后由 `main-full.yml` 全量执行）。
- **为什么变化？**
  落实 `/improve-codebase-architecture` 全仓实战审查的 Candidate 4 改进，消除测试子进程风暴、修复虚空清单测试并补齐 Node.js 钩子测试盲区。
- **哪些组件受到影响？**
  - 运行时与测试 `seam`：`modules/execution-gate/scripts/agate.py`。
  - 清理废弃清单：`modules/execution-gate/{hooks.json,plugin.json}`（已删）、`tests/test_slow_example.py`（已删）。
  - 测试与选测：`tests/test_ponytail_hook.py`（新增）、`tests/test_eng_flow_contracts.py`、`tests/test_related_tests.py`、`scripts/related_tests.py`、`modules/execution-gate/tests/{test_hooks,test_hard_gates_v1,test_verify_state_machine,test_inv_rule,test_path_guard,test_e2e_multilang}.py`。
  - 文档：`docs/harness/registry.json`、`docs/harness/components/{hooks-and-gates,scripts-contracts-and-ci}.md`、`docs/harness/CHANGELOG.md`。
- **原有操作方式是否发生变化？**
  本地与 PR 测试反馈明显更快，改坏根 `hooks.json` 或 `ponytail` Node 钩子现在会被自动化测试第一时间拦截；本机插件目录仍待全部改造完成后统一手动运行 `python scripts/install_plugin.py --install --verify` 同步。

---

## [v1.2.2] - 2026-12-13 — 项目质量闸单一事实源、全仓 `mypy` 零排除、Monorepo 选测修复与 CI 对齐（Candidate 3）

### 面向使用者的变更摘要
- **本次发生了什么变化？**
  1. **项目质量闸检查代码合并为单一事实源，安装防误覆盖**：删除 `modules/execution-gate/checks/template/` 下 8 个重复的 `.py` 检查脚本，统一由根目录 `tools/{eng_checks,doc_checks}` 提供核心实现并纳入 `install_plugin.py` 插件同步；`checks/run.py --install` 默认跳过覆写目标仓库已有的 `.pre-commit-config.yaml` 与 `layer_rules.toml`（需显式传 `--force` 才强制覆盖），并对同目录自装加保护防自删。
  2. **清理 `tools/doc_checks/reuse.py` 历史平板硬编码**：移除“个人非商用单机自托管”与“平板”前提，扩充 Windows/Linux/macOS/Node.js/Python/容器/Kubernetes/JVM/原生二进制/SaaS 等通用运行环境标记（保持 Termux/proot/ARM 兼容）。
  3. **全仓 `mypy` 零排除防线**：移除 `pyproject.toml` 中的 `exclude`，将 `modules/execution-gate/{scripts,checks}` 与 `modules/skill-engineering/scripts` 全部纳入检查，一次性修复 82 处类型隐患（含 `state_store.py` 跨平台分支、`package_skill.py` 同级动态导入与评测脚本 `None` 守卫），全仓 35 个源文件 0 报错。
  4. **修复 `scripts/related_tests.py` 的 Monorepo 漏测盲区并对齐 CI 与分层规则**：保留 `.as_posix()` Windows 路径归一化，补齐无 `__init__.py` 命名空间目录识别与非 Python/动态调用路径精准映射（新增 16 条单测）；修正 `layer_rules.toml` 注释并新增 `tools/` 基础层边界规则；在 `pr-fast.yml` 补齐 `--ts-guard`，在 `main-full.yml` 补齐全套静态/架构/文档治理门禁。
- **为什么变化？**
  落实 `/improve-codebase-architecture` 全仓实战审查的 Candidate 3 改进，消除双份模板漂移、覆盖目标仓库配置风险、PR 漏测与类型/CI 检查盲区。
- **哪些组件受到影响？**
  - 检查器与安装器：`tools/doc_checks/reuse.py`、`modules/execution-gate/checks/run.py`、`scripts/install_plugin.py`、`modules/execution-gate/checks/template/`。
  - 类型与选测：`pyproject.toml`、`modules/execution-gate/scripts/state_store.py`、`modules/skill-engineering/scripts/*.py`、`scripts/related_tests.py`。
  - 边界与 CI：`layer_rules.toml`、`.github/workflows/{pr-fast,main-full}.yml`。
  - 测试与文档：`tests/test_related_tests.py`、`tests/test_ops_and_installer.py`、`tests/test_eng_flow_contracts.py`、`tests/test_eng_flow_adversarial.py`、`modules/execution-gate/tests/{test_checks,test_cross_lang_arch_and_tools,test_ts_guard}.py` 及对应 `docs/harness/` 文档。
- **原有操作方式是否发生变化？**
  对已有自定义配置的老项目执行 `checks/run.py --install` 不再覆盖原有规则（如需覆写可加 `--force`）；全仓 `mypy` 与 PR/主分支 CI 门禁更完整；本地插件同步仍待所有改造完成后统一执行 `python scripts/install_plugin.py --install --verify`。

---

## [v1.2.1] - 2026-12-13 — 原生 `run_workflow` 编排与跨项目资产寻址重构（Candidate 1）+ `gate_core.cap()` 热修

### 面向使用者的变更摘要
- **本次发生了什么变化？**
  1. **原生 `run_workflow` 编排端到端跑通并支持跨项目运行**：新增顶层执行入口 `workflows/entrypoints/code_review.workflow` 与 `workflows/entrypoints/skill_eval.workflow`；拆清插件资产根（`plugin_root`）与目标业务工作区（`target_workspace`）；去 `jsonschema` 硬依赖并提供纯标准库回退校验；`code_review_workflow.py` 补齐 `smell-baseline.md` 与目标仓库 `CODING_STANDARDS.md` 挂载。
  2. **打通 `skill_eval_workflow.py` P4→P5→P7 真实闭环**：P4 动态注入真实 8 维度 Rubric 锚点对接 `score_review.py`；P5 通过 `finish.response` 带回隔离分支产物落盘并由只读 Grader 生成 `grading.json` 与 `timing.json` 供 `aggregate_benchmark.py` 聚合；P7 同步镜像 `quality_gates_report.json` 到 `target_workspace/.scratch/skill-engineering/` 对齐 `execution-gate`。
  3. **修复跨平台脚本与全仓技能死链**：修复 `validate_skill.py` 在 Windows 下校验 JS 代码块的文件锁 Bug，为全部 7 个技能工程脚本补齐 UTF-8 stdio 编码；更新 `contracts/external-dependencies.json` 至 46 技能内化托管基线；在 `rules/AGENTS.md` 补充插件资产根寻址约定，并批量修正 `project-checks`、`eng-flow`、`code-review`、`skill-engineering`/`skill-creator`/`skill-optimizer` 及参考手册中的失效路径、假工具名与替换残骸。
  4. **热修 `gate_core.cap()` 截断 Bug**：修复长会话读取超过 50 个文件时 `cap()` 保留最老条目而丢弃最新文件导致 `INV` 误拦截的 P0 缺陷（改为保留最新条目并将 `MAX_LIST` 提升至 200）。
- **为什么变化？**
  落实 `/improve-codebase-architecture` 全仓实战审查的 Candidate 1 改进与现场捕获的 `cap()` 缺陷，确保 `eng-flow` 编排器、脚本与技能在外部业务项目中开箱即用。
- **哪些组件受到影响？**
  - 编排与入口：`workflows/code_review_workflow.py`、`workflows/skill_eval_workflow.py`、`workflows/entrypoints/{code_review,skill_eval}.workflow`。
  - 脚本与契约：`modules/skill-engineering/scripts/*.py`、`contracts/external-dependencies.json`、`modules/execution-gate/scripts/gate_core.py`。
  - 规则与技能：`rules/AGENTS.md`、多份核心 `SKILL.md` 与 `references/*.md`。
  - 测试与文档：`tests/test_workflows.py`、`modules/execution-gate/tests/test_hard_gates_v1.py` 及对应 `docs/harness/` 文档。
- **原有操作方式是否发生变化？**
  外部业务项目中运行代码评审、技能评测和 `project-checks` 不再报路径找不到；因本次修改了 `SKILL.md`，请由使用者确认后在本地终端执行 `python scripts/install_plugin.py --install --verify` 同步至本机插件目录。

---

## [v1.2.0] - 2026-12-13 — 全局硬闸门运行时深度重构（Candidate 2）与 `eng-flow` 跨项目自动触发

### 面向使用者的变更摘要
- **本次发生了什么变化？**
  1. **新增插件级全局入口规则 `rules/AGENTS.md`**：以后在任意业务项目下发多步开发、新功能、重构或复杂排错任务时，AI 会自动读取 `eng-flow` 并声明 `S/M/L` 档位推进，不再需要每次手动输入 `/eng-flow`（纯问答、单行小改或显式单技能调用自动豁免）。
  2. **修复全局硬闸门跨项目实战断点**：修复 `GATE_HOME` 被 `PLUGIN_ROOT` 劫持导致 `Stop` 钩子中项目质量闸 100% 静默跳过的问题；新增 `state_store.py` 跨进程文件锁与唯一临时文件写入，彻底根治并行读/改文件竞态丢状态；消除 `agate.py` 对 `gate_core.py` 的 monkey-patch 侵入，改走纯决策接口并补齐 `apply_edits.verify`、`call_mcp_tool` 关键通道与驼峰 `isError` 错误识别。
  3. **落实防误伤与职责解耦**：变更追踪严格限定在当前工作区内（往 `%TEMP%` 或对话产物目录写 `.html`/`.py` 不再误报前端/代码未验收）；将 `docs_governance.py` 从 `Stop` 钩子剥离并收口至 `pre-commit` 与云端 CI，彻底消除 8 秒超时倒挂与中途暂停卡死；二次 `Stop` 释放后自动清理已释放项防重复刷日志；严格锁定 2 次失败熔断机制（无关命令不再偷偷解锁，且 `reset-circuit` 自动定位真实 `plugin_data/eng-flow`）；净化 `install_plugin.py` 同步 `rules/` 并排除嵌套旧清单与测试目录。
- **为什么变化？**
  落实 `/improve-codebase-architecture` 全仓实战审查的 Top 推荐（Candidate 2）及用户提出的“跨项目自动触发 `eng-flow`”诉求。
- **哪些组件受到影响？**
  - 新增：`rules/AGENTS.md`、`modules/execution-gate/scripts/state_store.py`。
  - 更新：`modules/execution-gate/scripts/gate_core.py`、`modules/execution-gate/scripts/agate.py`、`scripts/install_plugin.py`、`tests/test_docs_governance.py`、`tests/test_ops_and_installer.py`、`modules/execution-gate/tests/test_hard_gates_v1.py`。
  - 文档：`docs/harness/registry.json`、`docs/harness/components/hooks-and-gates.md`、`docs/harness/components/mcp-rules-and-plugins.md`、`docs/harness/components/scripts-contracts-and-ci.md`、`docs/harness/maintenance-and-governance.md`、`docs/harness/CHANGELOG.md`。
- **原有操作方式是否发生变化？**
  更省心、更准确：新开对话后 `eng-flow` 在所有项目自动生效；临时目录写报告不再被前端验收误拦；任务中途停顿/交接不再被文档门禁卡死；熔断触发后必须原失败验证转绿或显式重置。

---

## [v1.1.2] - 2026-12-12 — `/retro` 复盘沉淀：修复前端误判、接通云端架构/类型检查与刷新基线状态

### 面向使用者的变更摘要
- **本次发生了什么变化？**
  1. **修复 `execution-gate` 误把组件文档判成前端代码**：`gate_core.py` 的 `is_front()` 改为仅对真实前端后缀或前端目录下的源码文件生效，修改 `docs/harness/components/*.md` 不再误触发“缺少 Chrome DevTools 验证”拦截，并补齐回归测试。
  2. **接通已有但未上云的静态质量闸**：`.github/workflows/pr-fast.yml` 新增云端架构分层边界检查（`tools.eng_checks --arch`）与文档规则检查（`tools.doc_checks --changed`）；`pyproject.toml` 的 `mypy` 范围扩展至 `scripts/`、`workflows/`、`tools/`。
  3. **清理历史文档误导与刷新验收状态**：为 2026-12-11 两份旧基线文档顶部添加“历史快照”头标指向 [docs/harness/README.md](README.md)，并将 [ACCEPTANCE-REPORT.md](ACCEPTANCE-REPORT.md) 更新为 PR #1 已合入且 `main` 分支保护已生效的最新事实。
- **为什么变化？**
  执行 `/retro` 会话复盘，按“结构化自动化检查优先于散文”原则把复盘暴露的误判 Bug 与云端检查缺口一次性固化进代码与 CI。
- **哪些组件受到影响？**
  - 代码与配置：`modules/execution-gate/scripts/gate_core.py`、`modules/execution-gate/tests/test_verify_state_machine.py`、`.github/workflows/pr-fast.yml`、`pyproject.toml`。
  - 文档：`docs/2026-12-11-antigravity-baseline.md`、`docs/2026-12-11-plugin-health-audit.md`、`docs/harness/ACCEPTANCE-REPORT.md`、`docs/harness/components/hooks-and-gates.md`、`docs/harness/components/scripts-contracts-and-ci.md`、`docs/harness/CHANGELOG.md`。
- **原有操作方式是否发生变化？**
  无破坏性变化；以后修改 `docs/harness/components/` 下的手册不再遇到前端验证误拦，PR 云端检查覆盖更完整。

---

## [v1.1.1] - 2026-12-12 — 全流程工作流验收加固：修复技能发布门禁误拦、封堵绕过与优化新手文档

### 面向使用者的变更摘要
- **本次发生了什么变化？**
  1. **修复 `SKILL_RELEASE_GATE` 误拦非技能同步**：当你只改了 `gate_core.py`、`hooks.json` 等非技能代码时，单段 `python scripts/install_plugin.py --install --verify` 经 SHA-256 核验确认技能资产字节级零漂移后将自动放行；若改了任意技能文件、首次安装或使用重复/缩写参数与复合命令，仍严格 Fail-Closed 拦截（同步关闭 `install_plugin.py` 的 `argparse` 参数缩写）。
  2. **加固双层文档同步门禁与 Windows 兼容性**：修复 Stop 钩子调用 `checks/run.py` 在 Windows 下的 GBK 解码报错、封堵二次 Stop 早退跳过 `DOCS_GOVERNANCE` 的路径；增强 `scripts/docs_governance.py` 对中文文件名（`core.quotePath=false`）、`git mv` 重命名旧路径（`--no-renames`）、紧急例外 `deferred_docs` 覆盖范围及仅改 `registry.json` 绕过 `.md` 更新的拦截；为 `.github/workflows/docs-governance.yml` 补充只读权限声明与 `env` 传参。
  3. **落实独立 User-Advocate 文档验收改进**：在 [troubleshooting.md](troubleshooting.md) 补齐 `SKILL_RELEASE_GATE` 排查条目与 Windows PowerShell 可直接复制的 `CIRCUIT_OPEN` 重置命令；在 [tutorials.md](tutorials.md) 新增“修小 Bug（S 级）”模板并注明同步门禁边界；理顺根目录 `README.md` 与手册/交接指南中的状态口径与跳转链接。
- **为什么变化？**
  按 `eng-flow` 全流程执行独立非技术用户视角验收、双轴代码评审与影响面实证，闭环上一轮遗留问题并封堵实测发现的安全与体验隐患。
- **哪些组件受到影响？**
  - 代码与 CI：`modules/execution-gate/scripts/gate_core.py`、`scripts/install_plugin.py`、`scripts/docs_governance.py`、`.github/workflows/docs-governance.yml`、`tests/test_docs_governance.py`、`modules/execution-gate/tests/test_hard_gates_v1.py`、`modules/execution-gate/tests/test_agate.py`。
  - 手册文档：`README.md`、`docs/harness/README.md`、`docs/harness/HANDOVER.md`、`docs/harness/troubleshooting.md`、`docs/harness/tutorials.md`、`docs/harness/maintenance-and-governance.md`、`docs/harness/components/hooks-and-gates.md`、`docs/harness/components/skills-global-and-builtin.md`、`docs/harness/CHANGELOG.md`。
- **原有操作方式是否发生变化？**
  更省心：只改非技能插件资产时可直接用 `python scripts/install_plugin.py --install --verify` 同步；其他所有日常命令与门禁规则不变。

---

## [v1.1.0] - 2026-12-12 — 建立 Harness 完整知识基准与双层强制文档同步治理体系

### 面向使用者的变更摘要
- **本次发生了什么变化？**
  1. 在仓库 `docs/harness/` 下建成了完整的《Harness 使用与学习手册》，100% 盘点并逐一讲解了当前实际运行的 112 个核心组件（46 个 `eng-flow` 技能、9 个全局/Agent 技能、4 组 Hooks、5 类子代理、2 个原生编排器、6 项插件、4 份规则、5 个 MCP Servers、24 个脚本、4 份专家清单、3 条 CI 流水线）及 17 个平台内置技能边界。
  2. 新增了双层强制文档同步治理机制：
     - **第一层（Harness 内部）**：在 `modules/execution-gate/scripts/gate_core.py` 的 `Stop` 钩子中接入 `scripts/docs_governance.py`，改了工作流却没同步手册时，Agent 无法正常结束任务。
     - **第二层（GitHub 独立合并）**：新增 `.github/workflows/docs-governance.yml` 独立校验 PR 的 Git Diff 与文档一致性（启用 `main` 分支保护后作为必需检查强制锁合）。
  3. 在 `.pre-commit-config.yaml` 中同步接入本地提交前 `docs-governance` 钩子。
- **为什么变化？**
  解决系统持续演进后“不知道装载了什么、怎么用、为何这么跑、文档逐渐过时”的根因问题，让使用者真正掌控自己的 Harness，并通过机器强制门禁确保手册永远与实现同步。
- **哪些组件受到影响？**
  - 新增：`docs/harness/**` 全套知识基准与 `registry.json`、`scripts/docs_governance.py`、`.github/workflows/docs-governance.yml`、`tests/test_docs_governance.py`。
  - 更新：`modules/execution-gate/scripts/gate_core.py`（`Stop` 钩子新增文档治理强拦截）、`.pre-commit-config.yaml`、根目录 `README.md`。
- **原有操作方式是否发生变化？**
  - 日常使用现有技能和开发代码的方式**完全不变**。
  - **新增硬要求**：以后凡是修改工作流/技能/钩子/脚本/CI，在任务结束前和提 PR 合并前，必须同步增量更新受影响的手册与本 `CHANGELOG.md`（若为允许豁免的纯内部改动，需在 `docs/harness/doc-impact.json` 写明具体依据）。
- **哪些旧知识依然有效？**
  `eng-flow` S/M/L 分档路由、`execution-gate` 原有全部安全/测试/熔断规则、`ponytail` 精简模式、`install_plugin.py` 零漂移同步流程均完全有效。
- **使用者是否需要学习新内容？**
  建议花 5 分钟先读 [使用者交接指南 HANDOVER.md](HANDOVER.md)，了解手册入口和 2 条一键体检命令即可。
- **是否存在已知限制？**
  详见 [项目验收报告 ACCEPTANCE-REPORT.md](ACCEPTANCE-REPORT.md) 的“客观限制与未完成项”章节。
- **相关说明书位置**：
  [主手册入口 README.md](README.md) · [组件清单 component-inventory.md](component-inventory.md) · [维护与治理指南 maintenance-and-governance.md](maintenance-and-governance.md)

---

## [v1.0.0] - 2026-12-11 — `eng-flow` v1.0 全量内化落地（历史基线）

### 面向使用者的变更摘要
- **本次发生了什么变化？**：完成 `eng-flow` v1.0 单仓整合（合并工作流核心、构建验证、技能工程、精选工具、Ponytail、Execution Gate 与 2 个原生 `run_workflow` 编排器），建立 `layer_rules.toml` 分层边界、`scripts/install_plugin.py` 零漂移安装器与对抗契约测试。
- **历史基线档案**：见 `docs/specs/2026-12-11-eng-flow-v1-architecture-spec.md` 与 `docs/adr/`。
