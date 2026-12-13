# 系统架构与组件地图

> 本文档用图表和分层视图还原当前 Harness（Antigravity + `eng-flow` v1.0.0）的**真实运行架构**。所有节点与连线均对应实际存在的配置文件、代码或钩子，不含推测结构。

---

## 一、总体分层架构图

当前 Harness 由四层组成，从上到下分别是：**规则与意图层（软规范）→ 能力与编排层（Skills / Workflows / Subagents）→ 确定性拦截层（本地 Hooks + Git Hooks + 云端 CI）→ 工具与外部连接层（MCP / Scripts / Contracts）**。

```mermaid
flowchart TB
    User["使用者（提出任务 / 审批重大决策）"]

    subgraph L1["1. 规则与上下文注入层（软规范，自动加载）"]
        R1["工作区 AGENTS.md"]
        R2["user-preferences/AGENTS.md"]
        R3["antigravity-zh-prompt/AGENTS.md"]
        R4["agy-dart/AGENTS.md"]
        Pony["ponytail-mode Hook（动态注入 lite/full/ultra）"]
    end

    subgraph L2["2. 工作流路由与能力层（按需加载）"]
        Router["eng-flow 总路由（S / M / L / 独立专项）"]
        M1["workflow-core (10 Skills)"]
        M2["build-and-verify (12 Skills)"]
        M3["retro-and-high-ambition (8 Skills)"]
        M4["skill-engineering (3 Skills)"]
        M5["utilities / ponytail / execution-gate (13 Skills)"]
        GSkills["本机全局/Agent 技能 (9 Skills)"]
        WF["原生 run_workflow 编排器 (2 Python Scripts)"]
        Agents["子代理 (self / research / browser / image-generator / User-Advocate)"]
    end

    subgraph L3["3. 确定性硬闸门层（不依赖 AI 自觉）"]
        H1["第一层：execution-gate Hook (agate.py + gate_core.py)"]
        H2["项目级 Git Hooks (.pre-commit-config.yaml)"]
        H3["第二层：GitHub CI + 分支保护 (pr-fast / main-full / docs-governance)"]
        H4["非阻塞监控：agy-dart-lifecycle Hook"]
    end

    subgraph L4["4. 工具、契约与外部基础设施层"]
        MCP["MCP Servers (agy-dart_fast / agy-dart_context / github / serena / markitdown)"]
        Scripts["仓库脚本与检查器 (scripts/ + tools/ + modules/*/scripts/)"]
        Contracts["共享契约 (contracts/checklists/ + contracts/schemas/)"]
    end

    User --> L1
    L1 --> Router
    Router --> M1
    Router --> M2
    Router --> M3
    Router --> M4
    Router --> M5
    Router --> WF
    Router --> Agents
    User -.显式或自动触发.-> GSkills
    L2 --> H1
    H1 --> L4
    L2 --> H4
    L4 --> H2
    H2 --> H3
```

---

## 二、工具调用与生命周期拦截流（真实执行路径）

每当你发起一轮对话，Antigravity 会按固定生命周期触发挂载的 Hooks（定义在仓库 `hooks.json` 与本机 `~/.gemini/config/plugins/agy-dart/hooks.json`）：

```mermaid
sequenceDiagram
    participant U as 使用者
    participant A as Antigravity 主 Agent
    participant EG as execution-gate (agate.py)
    participant PN as ponytail-mode (antigravity-hook.js)
    participant AD as agy-dart-lifecycle
    participant DG as docs_governance.py

    Note over A,AD: 阶段 1：会话启动 (SessionStart)
    EG->>EG: 清理会话状态 + 写入心跳
    PN->>A: 注入当前 ponytail 档位约束 (默认 full)
    AD->>A: 注入工作区结构与 Git 快照

    U->>A: 提出工程任务需求
    Note over A,PN: 阶段 2：调用前 (PreInvocation)
    PN->>A: 同步最新 ponytail 状态
    AD->>A: 监控上下文与缓存状态

    loop 每次读写文件或执行命令
        Note over A,EG: 阶段 3：工具调用前 (PreToolUse)
        A->>EG: 提交工具名与参数
        EG->>EG: 校验高危命令(R1-R7)/受保护路径/先查后改(INV)/主分支保护/2次熔断
        alt 违规
            EG-->>A: decision="deny" + 拦截原因
        else 放行
            EG-->>A: decision="allow"
        end
        Note over A,EG: 阶段 4：工具调用后 (PostToolUse)
        A->>EG: 回传执行结果与退出码
        EG->>EG: 记录已读/已改文件、更新验证状态机与熔断计数
    end

    Note over A,DG: 阶段 5：任务结束前 (Stop 闸门)
    A->>EG: 请求结束本轮任务
    EG->>EG: 检查 1：代码/前端改动是否已跑真实测试？
    EG->>DG: 检查 2：工作流改动是否已同步知识手册？
    alt 任一检查失败
        EG-->>A: decision="continue" + 失败明细（强制拦截，不许结束）
    else 全部通过
        EG-->>A: 允许结束并向使用者交付结果
    end
```

---

## 三、仓库单向分层依赖边界（`layer_rules.toml`）

为了防止仓库内部模块互相纠缠，本仓库在 `layer_rules.toml` 中声明了严格的单向依赖规则，并由 `tools/eng_checks/arch.py` 在提交前和 CI 中自动拦截违规导入：

```mermaid
flowchart LR
    Scripts["scripts/（运维与治理脚本层）"] --> Workflows["workflows/（原生编排层）"]
    Scripts --> Modules["modules/（业务模块层）"]
    Scripts --> Contracts["contracts/（共享契约层）"]
    Workflows -.禁止直接 import modules/，仅通过子进程调用.-> Contracts
    Modules --> Contracts
```

- **已验证规则（来自 `layer_rules.toml`）**：
  - `contracts/`（共享契约层）禁止导入 `modules`、`workflows`、`scripts`。
  - `modules/`（业务模块层）禁止导入 `workflows`、`scripts`。
  - `workflows/`（原生编排层）禁止导入 `modules`、`scripts`（必须通过子进程或共享契约解耦）；顶层入口 `workflows/entrypoints/*.workflow` 将插件资产根（`plugin_root`）与目标业务工作区（`target_workspace`）拆分为两个正交接缝，确保跨项目无漂移运行。

---

## 四、四层质量与文档防线（纵深防御体系）

| 防线层级 | 执行位置 | 负责组件 | 检查时机 | 能否被 AI 靠“口头承诺”绕过？ |
|---|---|---|---|---|
| **第 1 层：会话执行硬闸门** | 本机 Antigravity 运行时 | `execution-gate` (`agate.py` + `gate_core.py`) + `scripts/docs_governance.py` | 每次工具调用前后 & 任务结束前（`Stop`） | **不能**（脚本返回 `deny` / 退出码 `2` 强制拦截） |
| **第 2 层：本地 Git 钩子** | 本机 Git 仓库 | `.pre-commit-config.yaml` + `tools/eng_checks` + `tools/doc_checks` + `scripts/docs_governance.py` | `git commit` / `git push` 时 | **不能**（除非显式 `--no-verify`，但会被第 4 层拦截） |
| **第 3 层：零漂移插件同步校验** | 仓库 ↔ 本机插件目录 | `scripts/install_plugin.py --verify` | 修改插件资产后同步与测试时 | **不能**（逐文件 SHA-256 哈希比对） |
| **第 4 层：GitHub 独立合并闸门** | GitHub 云端 Actions | `.github/workflows/pr-fast.yml` + `.github/workflows/docs-governance.yml` + Branch Protection | 开 PR 与合入 `main` 前 | **不能**（云端独立环境跑真实 diff，Required Status Check 未绿禁止合并） |

---

## 五、本机插件目录与仓库的映射关系

初学者最容易困惑的一点是：**“为什么改了仓库里的代码，Antigravity 里好像还没生效？”**

- **仓库目录（源码真源）**：本 Git 仓库 `cooler1oo/automatic-work`（维护代码、技能、文档、测试）。
- **本机运行目录（生效位置）**：`~/.gemini/config/plugins/eng-flow/`（Antigravity 启动时真正读取的插件位置）。
- **同步桥梁**：运行 `python scripts/install_plugin.py --install --verify`，它会把仓库中的 `plugin.json`、`hooks.json`、`contracts/`、`modules/`、`workflows/` 完整同步到本机运行目录，并校验全部文件 SHA-256 一致（排除 `modules/execution-gate/data/` 与 `adopted.json` 运行时状态文件）。
- **现状核验（已实证）**：在本项目调查基线时实测 `python scripts/install_plugin.py --verify` 返回 `[VERIFY OK] 144 files match SHA-256 exactly.`。
