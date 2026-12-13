# Eng Flow 全局工作流入口

- **默认路由**：收到多步开发、新功能落地、跨文件重构、复杂排错或 Agent Skill 生命周期任务时，必须先读取 `eng-flow` 技能（`SKILL.md`），在回复开头用一句话声明所选档位（`S` / `M` / `L` 或独立专项轨道）及理由，再按对应流程推进。
- **直接豁免**：纯问答、概念解释、简单单行修改或用户明确指定单个独立技能（如 `/diagnosing-bugs`、`/blast-radius`、`/code-review`）时直接执行，不强行套用完整分档流程。
- **档位升级**：`S` 档执行中若跨超 3 个文件、改动公共接口或出现架构歧义，立即升级到 `M` 档。
- **插件资产根寻址**：引用 `eng-flow` 内置脚本、检查清单、JSON Schema 或原生 `run_workflow` 入口时，默认根目录为 `~/.gemini/config/plugins/eng-flow`（若设置了环境变量 `ENG_FLOW_PLUGIN_ROOT` 则以其为准），切勿在外部业务项目中直接按相对路径访问。
