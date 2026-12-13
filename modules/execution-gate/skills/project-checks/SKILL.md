---
name: project-checks
description: "项目级质量闸。仅当用户明确要求“给这个项目装 checks / 跑架构边界 / 跑文档复用调研”时使用。不要因为项目里有 git、文档或 Python 就自动调用。"
---

# Project Checks

面向 Python、TS/JS 及全栈 Monorepo 的多语言项目级质量闸，**不是**全局 Stop 检查器。

## 它是什么

- `checks/run.py`：CLI，五个动作（均支持从子目录自动向上定位 `.git` 根并识别 **Language Profile**）：
  - `--status --target <项目>`：输出仓库 Language Profile（Python / TS/JS / fullstack Monorepo）并检查规则与 Git 钩子是否就位（缺一项退出码 1）。
  - `--install --target <项目>`：把通用多语言 `template/` 和三个 Git 钩子（`pre-commit` / `commit-msg` / `pre-push`）装进仓库根目录。
  - `--mode arch --target <项目>`：跑跨语言架构边界检查（`tools.eng_checks --arch`，Python 与 TS/JS 共用 `layer_rules.toml`）。
  - `--mode guard --target <项目>`：跑零依赖 TS/JS 双轨通用守卫（`tools.eng_checks --ts-guard`：密钥泄露、`.env` 暂存、`@ts-ignore`、`as any`、空 `catch {}`、`debugger;`、前端越权导入 Node 服务端模块）。
  - `--mode all --target <项目>`：跑交付前全量自检（`tools.eng_checks --all` 或文档检查），并按 Language Profile 自适应调用本地 `tsc --noEmit` / Biome / ESLint；若存在 `tsconfig.json` 但找不到 `tsc`，会输出显式 `WARNING` 而非静默跳过。
- `template/doc_checks/reuse.py`：检查设计文档里的 `## 复用调研` 表；strict 只对 `docs/tech`，lite 对 `docs/prd`/`docs/specs`/`docs/research`。
- `template/eng_checks/`：跨语言架构边界（`arch.py`）、TS/JS 双轨通用守卫（`ts_guard.py`）、人机解耦的提交信息/提交大小/工作区干净/未推送检查（`git_rules.py`）。
- `template/.pre-commit-config.yaml`：通用多语言模板（Python 文件触发 ruff，Python/TS/JS 共用跨语言 `arch-boundaries`，TS/JS 与 `.env` 触发 `ts-universal-guard`，所有项目触发 `commit-size` / `doc-checks` / `commit-msg` / `pre-push`；mypy 可按需启用）。

## 硬约束

1. **不要自动跑全量**：`--mode all` 只在用户点名时跑；Stop 钩子只会在项目里做 `--status`，不会自动跑全量。
2. **模板已去耦为通用默认**：`layer_rules.toml` 默认不强绑定特定目录，开箱即可安全安装；如需启用分层写库/依赖隔离限制，按需取消注释并填上本项目的目录前缀即可。
3. **`--install` 需要 `pre-commit`**：如果 `python -m pre_commit --version` 失败，先装依赖，不要改脚本绕过；安装失败时不会错误写入 `adopted.json`。
4. **`--status` 只认 git 仓库**：非 git 目录会报缺 7 项（有 `pyproject.toml` 时为 8 项），这是预期。
5. **`reuse.py` 是文档闸，不是代码闸**：它要求设计文档有“复用调研”表；没有设计文档的项目不要硬套。

## 典型用法

```powershell
# 只查，不改项目
python "$env:USERPROFILE\.gemini\config\plugins\eng-flow\modules\execution-gate\checks\run.py" --status --target .

# 已确认项目结构、并改好 layer_rules.toml 后，才装
python "$env:USERPROFILE\.gemini\config\plugins\eng-flow\modules\execution-gate\checks\run.py" --install --target .

# 跨语言架构边界
python "$env:USERPROFILE\.gemini\config\plugins\eng-flow\modules\execution-gate\checks\run.py" --mode arch --target .

# TS/JS 零依赖双轨通用守卫
python "$env:USERPROFILE\.gemini\config\plugins\eng-flow\modules\execution-gate\checks\run.py" --mode guard --target .

# 交付前全量检查（含自适应本地 tsc / Biome / ESLint）
python "$env:USERPROFILE\.gemini\config\plugins\eng-flow\modules\execution-gate\checks\run.py" --mode all --target .
```

## 和闸门的关系

- `execution-gate` 的 Stop 只在项目是 git 仓库时调用 `checks --status`：
  - 项目已在 `adopted.json` 签字且缺规则 → 拦一次。
  - 未签字且缺规则 → 只提示一次，不拦。
- 全量 `--mode all` 永远不自动跑；它是项目维护动作，不是每轮对话动作。
- `adopted.json` 在插件根，记录已签字项目；不要手改。

