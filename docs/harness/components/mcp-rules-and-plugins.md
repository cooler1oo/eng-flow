# 组件百科：MCP Servers、Rules 与已启用插件（15 个）

> 本页介绍支撑整个 Harness 运行的三大基础设施：**MCP Servers（外部工具连接）**、**Rules（软规范规则）** 和 **Plugins（已启用插件包）**。所有信息均来自你本机 `~/.gemini/config/` 与本仓库的脱敏实查；其中 27 条本机私有叠加层外部条目已在 `docs/harness/registry.json` 中从强校验 `components` 移至独立的 `external_overlay_reference` 参考字段，仅本仓库真实资产纳入强校验。

---

## 一、已启用插件（`~/.gemini/config/config.json`，6 项）

| 插件名 | 版本 | 实际位置 | 角色定位与包含能力 | 状态 |
|---|---|---|---|---|
| `eng-flow` | `1.0.0` | `~/.gemini/config/plugins/eng-flow/`（源仓库：`cooler1oo/automatic-work`） | **工程主工作流核心插件**：含 46 个 Skills、2 组 Hooks（`execution-gate` + `ponytail-mode`）、2 个 `run_workflow` 编排器、17 个契约文件。 | `enabled-active`（`runtime-verified`） |
| `agy-dart` | `1.21.19` | `~/.gemini/config/plugins/agy-dart/` | **高速工具与上下文引擎**：提供 1 个 Skill、1 组生命周期 Hook、1 份 Rule、2 个内置 MCP Servers（`agy-dart_fast`、`agy-dart_context`）和 1 个 Sidecar 仪表盘（`agy-dart/dashboard`）。 | `enabled-active`（`runtime-verified`） |
| `antigravity-zh-prompt` | `1.0.0` | `~/.gemini/config/plugins/antigravity-zh-prompt/` | **全流程中文约束插件**：提供 1 份 Rule，要求思考、工具摘要和最终回复全程用简体中文，同时保留英文代码/路径/报错原样。 | `enabled-active`（`runtime-verified`） |
| `user-preferences` | `1.0.0` | `~/.gemini/config/plugins/user-preferences/` | **个人协作习惯插件**：提供 1 份 Rule，约束通俗解释术语、常规技术自主决策、重大风险必须请用户拍板、按场景择优选择终端工具。 | `enabled-active`（`runtime-verified`） |
| `obsidian-prism` | `1.0.9` | `~/.gemini/config/plugins/obsidian-prism/` | **UI 视觉与遥测套件**：提供光学主题、动效、512K 遥测指示条与后台守护进程 Sidecar（`obsidian-prism/daemon`），不改变工程逻辑。 | `enabled-active`（`runtime-verified`） |
| `swarm` | 内置 | `~/.gemini/config/config.json`（Sidecar：`swarm/swarm_board`） | **多代理蜂群协作面板**：仅在用户显式输入 `/swarm` 时启用共享消息板协作，平时休眠不介入。 | `enabled-builtin-sidecar` |

---

## 二、活跃规则文件（Rules，5 份）

规则按 Antigravity 优先级加载：**工作区级（最高） > 全局插件级**，同一轮对话自动去重注入：

1. **工作区规则（`workspace-AGENTS.md`）**：`AGENTS.md`（仓库根目录）
   - 规定工程入口走 `eng-flow`、优先级为 `正确性 = 安全 > 简单性 > 可维护性 > 性能`、需求冲突停顿提问、实证完成必须跑通 `ruff`/`mypy`/`pytest`、保留 `scripts/related_tests.py` 的 `.as_posix()`、慢测试标 `@pytest.mark.slow`。
2. **工具与上下文优化规则（`agy-dart-AGENTS.md`）**：`~/.gemini/config/plugins/agy-dart/rules/AGENTS.md`
   - 指导优先使用批量检索（`batch_search`）、切片读取（`read_slices`）、原子编辑（`apply_edits`）、大日志沙盒执行（`ctx_execute`），避免重复读文件和上下文爆炸。
3. **全流程中文规则（`antigravity-zh-prompt-AGENTS.md`）**：`~/.gemini/config/plugins/antigravity-zh-prompt/rules/AGENTS.md`
   - 确保所有思考、步骤摘要与输出面向中文使用者，同时不强行翻译技术标识符。
4. **用户长期偏好规则（`user-preferences-AGENTS.md`）**：`~/.gemini/config/plugins/user-preferences/rules/AGENTS.md`
   - 面向非专业开发者用通俗语言解释术语、客观不敷衍；明确“自主执行 vs 必须拍板”的边界（如合并代码、改权限、删数据、花钱、涉密钥必问用户）。
5. **Eng Flow 全局工作流入口规则（`eng-flow-AGENTS.md`）**：`rules/AGENTS.md`（同步至 `~/.gemini/config/plugins/eng-flow/rules/AGENTS.md`）
   - 作为插件级全局常驻规则在所有项目自动生效：遇到多步开发、新功能、跨文件重构、复杂排错或技能工程任务时，自动引导先读取 `eng-flow` 并声明 `S/M/L` 档位；同时统一声明插件资产根路径约定（默认 `~/.gemini/config/plugins/eng-flow`，可用 `ENG_FLOW_PLUGIN_ROOT` 覆盖），纯问答、单行小改或显式单技能调用时直接处理不强行套壳。

---

## 三、MCP Servers（外部工具连接，5 个）

> **什么是 MCP（Model Context Protocol）？**  
> **通俗解释**：AI 界的“USB-C 通用接口标准”。以前接 GitHub 要写一套代码、接文档转换又要写一套；有了 MCP，只要配好对应的 MCP Server，Agent 就能用统一的方式调用外部工具。

### 1. `agy-dart_fast`（Eager 立即加载，`runtime-verified`）
- **来源**：随 `agy-dart` 插件内置。
- **核心工具（4 个）**：
  - `batch_search`：一次并行执行多条文本/正则/文件名/Git 搜索。
  - `read_slices`：批量读取多个文件的结构大纲或指定行区间。
  - `apply_edits`：原子化多文件编辑并可附带校验命令。
  - `run_checks`：并发执行多条短时间 Shell 检查命令（注意：Windows 下默认走 `cmd.exe`，单命令建议简单清晰，>60 秒长任务改用 `run_command`）。
- **安全约束**：所有工具调用同样受 `execution-gate` 统一适配器监控，无法绕过安检。

### 2. `agy-dart_context`（Lazy 懒加载，`static-verified`）
- **来源**：随 `agy-dart` 插件内置。
- **核心工具（8 个）**：`ctx_index`（长文档/URL 建全文检索索引）、`ctx_search`（检索索引内容）、`ctx_execute`（在沙盒里用脚本处理 >16 KB 的大日志/JSON/CSV）、`ctx_batch`、`ctx_resume`（上下文压缩后恢复检查点）、`ctx_stats`、`ctx_doctor`、`ctx_purge`。

### 3. `github`（Lazy 懒加载，`static-verified`）
- **来源**：`~/.gemini/config/mcp_config.json`，连接 `https://api.githubcopilot.com/mcp/`（鉴权凭据已脱敏配置于本机请求头，绝不写入仓库）。
- **核心能力（35+ 工具）**：读写 Issue/PR/评论、创建分支与 PR、合并 PR、查看提交与标签、触发 Copilot 评审、密钥扫描等。
- **与 `gh` CLI 的关系**：本机同时安装了已登录账号 `cooler1oo` 的 `gh` CLI（支持调用 GitHub REST API 如分支保护查询与配置），两者互为补充。

### 4. `serena`（Lazy 懒加载，`static-verified`）
- **来源**：`~/.gemini/config/mcp_config.json`，通过 `uvx serena-agent start-mcp-server --context=antigravity --project-from-cwd` 启动。
- **核心能力**：提供符号级语义代码导航与编辑（`activate_project`、`initial_instructions`、`serena_repl`），适合大型代码库跨文件重构。

### 5. `markitdown`（Lazy 懒加载，`static-verified`）
- **来源**：`~/.gemini/config/mcp_config.json`，通过 `uvx markitdown-mcp` 启动。
- **核心能力**：提供 `convert_to_markdown` 工具，把 Word/PDF/PPT/Excel/网页等格式转成干净的 Markdown 供 Agent 阅读。
