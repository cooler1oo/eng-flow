# 系统维护、自主管理与双层治理指南

> 本页教会你如何像“系统主人”一样检查状态、安全增删改组件、执行增量文档更新、理解双层强制闸门，以及在万一需要紧急跳过时如何走受控审批流程。

---

## 一、日常系统状态巡检（4 条核心命令）

不需要记复杂参数，日常只需记住这 4 条只读巡检命令（均在仓库根目录运行）：

```powershell
# 1. 检查仓库与本机插件目录是否 100% 零漂移同步
python scripts/install_plugin.py --verify

# 2. 检查知识手册与实际组件是否一致、链接和敏感词是否干净
python scripts/docs_governance.py --check-all --mode working-tree

# 3. 检查项目级 Git 质量闸是否完整安装
python modules/execution-gate/checks/run.py --status --target .

# 4. 离线检查上游追踪清单结构是否健康
python scripts/check_upstream.py --offline
```

---

## 二、安全修改、新增或移除组件的标准流程

无论你是新增一个 Skill、修改一个 Hook，还是调整 CI 流水线，都遵循同一个安全闭环：

1. **切独立分支**（绝不在 `main` 上直接改代码）：`git checkout -b feat/<任务名>`。
2. **先看影响面**：在 `docs/harness/registry.json` 的 `impact_rules` 中查看该路径关联了哪几份手册。
3. **实施代码/配置改动**，并补齐或更新 `tests/` 下的自动化测试。
4. **增量更新知识基准**（只改受影响的部分，绝不重写整本手册）：
   - 新增/删除组件 → 更新 `docs/harness/registry.json` 与 `docs/harness/component-inventory.md`。
   - 改动组件行为 → 只更新 `docs/harness/components/` 下对应的那一篇百科小节。
   - 改动了用户操作方式或架构 → 对应更新 `workflows-and-scenarios.md` / `architecture.md` / `tutorials.md`。
   - 每次重要工作流变更 → 在 `docs/harness/CHANGELOG.md` 顶部追加一条「面向使用者的变更摘要」。
5. **本地实证验证**：
   ```powershell
   ruff check .
   ruff format --check .
   mypy
   python -m pytest tests/ -m "not slow" -q
   python scripts/docs_governance.py --check-all --mode working-tree
   ```
6. **若修改了插件运行时资产**（`plugin.json`、`hooks.json`、`contracts/`、`modules/`、`rules/`、`workflows/`），同步到本机并验哈希：
   ```powershell
   python scripts/install_plugin.py --install --verify
   ```
   > **同步边界提示**：若本次仅修改了非技能资产（如 `gate_core.py`、`hooks.json`、`workflows/`），单段 `install_plugin.py --install` 在技能资产字节级零漂移时会被 `SKILL_RELEASE_GATE` 自动放行；若修改了 `modules/*/skills/**` 下的技能文件，则需先通过 `/skill-engineering` 质量门禁（`quality_gates_report.json` 为 PASS）或由使用者本人在本地终端手动同步。
7. **提 PR 过 GitHub 第二层独立闸门** → 全部 Required Status Checks 变绿后由你批准合并。

---

## 三、备份与安全回滚

- **代码与文档回滚**：因为所有工作都在独立 Git 分支完成、且 `main` 受分支保护，任何已提交的错误改动都可以通过 `git revert <commit>`（保留审计历史的安全撤销）恢复，绝不要对 `main` 执行 `git push --force`。
- **本机插件目录恢复**：如果不小心改坏了本机 `~/.gemini/config/plugins/eng-flow/`，只需切回仓库的 `main` 分支运行 `python scripts/install_plugin.py --install --verify`，即可瞬间一键还原到干净基线。

---

## 四、高风险操作与必须取得使用者授权的红线

以下操作严禁由 Agent 擅自决定，**必须由你审阅风险与利弊后明确授权**：

- 合并 PR 到 `main`、打发布标签、修改 GitHub 分支保护或 Rulesets。
- 改变仓库公开性（Public ↔ Private）、修改所有权或权限边界。
- 删除重要数据/文件、大范围重构现有 Harness 核心架构。
- 涉及密钥、Token、凭据、外部付费服务或不可逆操作。
- 启用「受控紧急例外」临时跳过文档同步检查。

---

## 五、双层强制文档同步治理机制详解

### 5.1 两层独立闸门如何配合

1. **第一层（本地 `pre-commit` 提交前项目质量闸）**：
   - 位置：`.pre-commit-config.yaml` 中的 `docs-governance` 钩子，调用 `python -B scripts/docs_governance.py --check-all --mode staged`。
   - 职责解耦：文档同步治理在提交前与 PR 阶段强拦截，不再挂载于全局 `Stop` 钩子，避免与 `Stop` 8 秒超时预算冲突以及误锁中途提问或 `handoff` 暂停。
2. **第二层（GitHub 独立合并闸门）**：
   - 位置：`.github/workflows/docs-governance.yml`（Job 名称：`docs-governance`），配合 GitHub `main` 分支保护的 Required Status Check。
   - 独立性保证：完全在 GitHub 云端干净环境中，直接基于 `git diff origin/main...HEAD` 与仓库文件独立运行 `scripts/docs_governance.py --check-all --mode pr --base origin/main`，**绝不读取也不信任第一层的任何本地声明**。

### 5.2 Fail-Closed 原则与纯内部变更豁免

- **默认阻断（Fail-Closed）**：只要命中工作流影响路径却没更新对应文档、或改动路径无法归类、或链接损坏、或检测到敏感路径，一律阻断。
- **纯内部变更合法放行条件**：当且仅当改动的是允许纯内部豁免的路径（如内部脚本重构、代码注释调整；**不含** `SKILL.md`、`hooks.json`、`plugin.json`），维护者可在 `docs/harness/doc-impact.json` 中写明：
  ```json
  {
    "classification": "internal-only",
    "changed_files": ["scripts/related_tests.py"],
    "justification": "仅优化内部 AST 解析变量命名，命令行参数、退出码与用户可见行为均无变化",
    "evidence": "pytest tests/ 全部通过，diff 仅涉及局部变量重命名"
  }
  ```
  脚本会校验 `changed_files` 覆盖本次受影响文件、理由 >= 15 字且不含“无需更新文档”等敷衍模板词，合格才放行。

### 5.3 受控紧急例外（Emergency Waiver）

极少数生产应急场景（如立刻修一个导致全线卡死的 Bug，暂时来不及写完整文档），允许经**使用者明确授权**后在 `docs/harness/waivers.json` 登记一条有时效的紧急例外：

```json
{
  "waivers": [
    {
      "id": "WAIVER-2026-001",
      "approved_by_user": true,
      "user_approval_ref": "用户在对话/Issue #XX 中明确批准本次紧急跳过",
      "reason": "紧急修复 Stop 钩子死锁问题",
      "risk": "手册中对新错误码的说明暂时滞后",
      "deferred_docs": ["docs/harness/troubleshooting.md"],
      "compensation_ticket": "Issue #XX（48 小时内补齐文档）",
      "expires_at": "2026-12-15T23:59:59Z"
    }
  ]
}
```
- **铁律**：Agent **绝不可自行填写或批准自己的例外**；例外一旦过期或缺少任意必填审计字段，门禁自动重新阻断。
