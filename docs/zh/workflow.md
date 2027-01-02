<sub>[English](../workflow.md) · **中文**</sub>

# diting 开发工作流

一个改动从想法走到合入 `main` 的完整闭环：
新切分支 → OpenSpec 提案（含六端面 `## Surfaces`）→ 测试先行 + 实现 +
同类回归防线 → `make check` 全绿 → **同 PR 归档** → CI 绿灯 → squash 合入。

> **中英双语同步**：本文档对应英文版 [`docs/workflow.md`](../workflow.md)。
> 任何一边的修改都必须在同一个 PR 里同步另一边。

## 分支规范 — 强制新分支

所有改动**必须**从最新 `main` 切出独立分支，严禁直接向 `main` 提交或推送
（克隆仓库后执行一次 `git config core.hooksPath .githooks` 启用本地拦截钩子）：

| 前缀 | 适用范围 |
|---|---|
| `feature/<name>` | 新增能力或端面扩展 |
| `fix/<name>` | 缺陷修复（必须附带 Bug-to-Guard 同类排查与防线） |
| `refactor/<name>` | 不改变外部行为契约的内部重构或文档体系重构 |
| `chore/<name>` | 版本发布、依赖升级、工程脚本维护 |

分支名保持简短的 kebab-case（如 `feature/eddystone-decoder`、`fix/menubar-command-export`）。

## 单次变更的 OpenSpec 2.x 流程

所有改变可观察行为的分支都必须携带 OpenSpec change，并通过锁定的
`@fission-ai/openspec@2.2.0`（`python3 scripts/openspec_check.py`）严格校验。

### 1. 起草提案（Propose）

使用 `openspec-propose` 技能或执行：

```bash
npx --yes @fission-ai/openspec@2.2.0 new change <kebab-name>
```

每个变更目录（`openspec/changes/<kebab-name>/`）包含四份文件：

| 文件 | 内容要求 |
|---|---|
| `proposal.md` | **Why** + **What Changes** + **`## Surfaces`**（逐项声明对 `CLI` / `TUI` / `Daemon` / `Menu Bar` / `Relay` / `Mobile` 六端面的影响，由 `./scripts/check-design.sh` 强制校验）+ **Impact** |
| `design.md` | 关键设计决策、备选与否决方案、潜在风险 |
| `tasks.md` | 实施清单（严禁把「提 PR」「等 CI」「合入」「真机手工验收」写成任务复选框） |
| `specs/<capability>/spec.md` | 规范增量（`### ADDED Requirement: ...`、`### MODIFIED Requirement: ...`、`### REMOVED Requirement: ...`） |

### 2. 实现与本地验证

1. 编写新测试前，先同步更新 `tests/TESTING.md` 与 `docs/zh/TESTING.md`。
2. 完成产品代码与自动化测试，并对新增回归防线做变更敏感度验证（Mutation Sanity）。
3. 若改动涉及 `src/diting/companion/protocol/` 或共享 BLE/OUI 字典，执行 `make sync-mobile` 同步 `../diting-mobile` 并跑通 Dart 协议一致性测试。
4. 勾选已完成的 `tasks.md` 条目，并在本地跑通 `make check`。

### 3. 同 PR 归档（Archive）

当 `tasks.md` 全部完成并通过校验后，**必须在同一个 PR 合入前完成归档**
（`./scripts/check-design.sh` 会自动阻断全部勾选但未归档的变更）：

```bash
npx --yes @fission-ai/openspec@2.2.0 archive <kebab-name> --yes
```

归档会将增量合并进权威规范 `openspec/specs/<capability>/spec.md`，并将提案移入
`openspec/changes/archive/<YYYY-MM-DD>-<kebab-name>/`。

### 4. PR、CI、Squash 合入与全自动发版交付

使用文件参数安全提交与创建 PR（`git commit -F <path>`、`gh pr create --body-file <path>`），
完整填写 `## Surfaces`、`## Regression Guard & Class-Wide Sweep`（修 Bug 必填）与
`## Acceptance`。必需 CI 检查全部绿灯后，立即执行 `gh pr merge --squash --delete-branch`
并快进更新本地 `main`。当交付可发版迭代或响应发版/安装请求时，端到端自动执行版本号升级、
`vX.Y.Z` 标签推送、受影响端面部署（`relay/` 与 `ccy.dev`/`ccy.pub` `install.sh` 溯源同步）、
本机升级验收与结构化发版测试报告，沿用既有访问与受众策略，无需中途停顿等待人工确认。

## Capability 与 Change 的关系

- **Capability**（`openspec/specs/<capability>/spec.md`）—— 长期维护的能力契约
  （全部 33 个权威规范索引见 [`openspec/README.md`](../../openspec/README.md)）。
- **Change**（`openspec/changes/<id>/` → `openspec/changes/archive/...`）—— 一次离散的迭代工作单元，可同时演进一个或多个 Capability。

## 四层自动化测试与工程纪律

| 层级 | 执行命令 | 目录位置 |
|---|---|---|
| Python 单元 + CLI + TUI 烟雾测试（EN & ZH） | `uv run pytest` 与 `DITING_LANG=zh uv run pytest` | `tests/test_*.py` |
| Relay Worker + Durable Object + D1 单测 | `(cd relay && npm test)` | `relay/test/` |
| Swift Helper + 菜单栏 Vision 像素 OCR 与末尾像素差分 | `(cd helper && swift test)` | `helper/Tests/DitingMenuBarTests/` |
| TUI 合成视觉快照回归 | `uv run python scripts/tui_snapshot.py --mode regression --check` | `snapshot-output/` |
| 工作流、OpenSpec、归档卫生、双语对称、协议哈希与克制 UX 校验 | `./scripts/check-design.sh`（含 `scripts/check_calm_ux.py`） | `scripts/` |

真机探索快照（`uv run python scripts/tui_snapshot.py --mode explore`）仅用于本地实机巡检，不纳入无状态 CI。

### 缺陷防控与举一反三（修 Bug 强制四步法）

单点修掉表面报错不算完成。迭代、评审或实机自检中发现任何既有缺陷时，必须走完四步：

1. **针对性回归用例 + 变更敏感度验证**：编写可复现缺陷的自动化测试，并故意破坏一次修复点确认测试确实变红。
2. **举一反三同类排查（Class-Wide Sweep）**：提炼底层故障模式（如 POSIX `/bin/sh` 非法 `exec VAR=val`、无时区时间换算、TCC 遮蔽态分支遗漏、中文模式漏翻 CLI 报错），在全仓（及 `diting-mobile` 跨仓共享层）检索所有同类调用点并一并修复。
3. **参数化 / 不变量级防线**：将单点测试升级为参数化矩阵或源码结构不变量断言，彻底封死整类回归风险。
4. **PR 与发版报告留痕**：在 PR 正文填写 `## Regression Guard & Class-Wide Sweep`，发版时汇总进结构化测试报告（[`docs/zh/RELEASE.md`](RELEASE.md)）。

### Push 前统一门禁（`make check`）

提交或更新任何 PR 前执行 `make check`：

```bash
uv run ruff check src tests scripts
uv run pytest
DITING_LANG=zh uv run pytest
(cd relay && npm test)
(cd helper && swift test)
uv run python scripts/tui_snapshot.py --mode regression --check
./scripts/check-design.sh
```

## 开发者源码路径 vs 最终用户分发路径

两套路径可在同一台 Mac 上互不干扰地共存：

- **开发者源码路径**（`git clone` + `uv sync --all-groups` + `make helper` +
  `uv run diting`）：`_helper.find_helper()` 始终优先命中仓库内的
  `helper/diting.app`。
- **最终用户安装路径**（国内 `curl -fsSL https://ccy.pub/diting/install | bash`、
  全球 `https://ccy.dev/diting/install`，或 `brew install --cask chenchaoyi/tap/diting`）：
  安装经 Apple Developer ID 签名并官方公证的独立二进制与 universal2 `diting.app`
  （`curl` 落于 `~/.local/share/diting/` 与 `~/Library/Application Support/diting/diting.app`；
  Homebrew 落于 `/Applications/diting.app`）。发版细则见 [`docs/zh/RELEASE.md`](RELEASE.md)。

## CHANGELOG 与中英双语对称

- **仅在发版时汇总 CHANGELOG**：日常功能与修复 PR 不要改动 `CHANGELOG.md`；
  正式切 `vX.Y.Z` 版本时由发版 PR 依据归档提案同步更新 `CHANGELOG.md` 与 `docs/zh/CHANGELOG.md`。
- **中英双语对称**：`src/diting/i18n.py` 改动必须中英文同提；`README.md`、
  `DEVELOPMENT.md`、`tests/TESTING.md`、`helper/README.md`（对应 `docs/zh/HELPER.md`）、
  `docs/<file>.md` 与 `docs/explainers/<file>.md` 的任何改动必须在同一 PR 同步对应
  `docs/zh/` 文件（由 `./scripts/check-design.sh` 自动校验）。

## 何时无需新建 OpenSpec 提案

- 纯文档、README 或发版 CHANGELOG 整理（走 `refactor/` 或 `chore/` 分支，仍须跑通 `make check`）。
- 不涉及产品功能契约变更的紧急 CI 环境修复。
