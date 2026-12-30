<sub>[English](../workflow.md) · **中文**</sub>

# diting 开发流程

一个改动从想法走到合入主干的全过程。简而言之：新分支 → 起 spec
change（含 `## Surfaces`）→ 实现 + 测试 + 同类防控 → `make check` →
**同 PR 归档** → CI → squash 合入。任何一步漏掉，PR 不合入。

> **中英文同步**：本文档对应英文版
> [`docs/workflow.md`](../workflow.md)。任何一边的修改都必须在同一个
> PR 里同步另一边。

## 分支策略 — 强制新分支

每个改动**必须**走分支，不允许直接 commit 到 `main`。从最新的
`main` 切分支：

| 前缀 | 用于 |
|---|---|
| `feature/<name>` | 新能力或扩展 |
| `fix/<name>` | 缺陷修复 |
| `refactor/<name>` | 内部清理，无可观察行为变更 |
| `chore/<name>` | 工具链 / 依赖 / 不改 `openspec/` 的纯文档变更 |

分支名简洁、有描述性、kebab-case（`feature/eddystone-decoder`、
`fix/airpods-modal-crash`）。PR 模板会让你确认分支是从最新 `main`
切出的；评审者会检查。

`main` 出问题需要紧急修时也走 `fix/`，不能直接 push。分支生命周期
越短越好——长寿命的 feature 分支意味着痛苦的 rebase。

## 单 change 的 spec 流程（OpenSpec 2.x）

每个会改变可观察行为的分支都带一个 OpenSpec change，使用锁定的
`@fission-ai/openspec@2.2.0`（`python3 scripts/openspec_check.py`）校验。
跨客户端技能落在 `.agents/skills/openspec*` 与 `.claude/skills/openspec*`。

### 1. Propose（起草）

使用 `openspec-propose` 技能或运行：

```bash
npx --yes @fission-ai/openspec@2.2.0 new change <kebab-name>
```

每个 change 含四个文件：

| 文件 | 内容 |
|---|---|
| `proposal.md` | **Why** + **What Changes** + **`## Surfaces`**（显式声明对 `CLI` / `TUI` / `Daemon` / `Menu Bar` / `Relay` / `Mobile` 6 个端面的影响，由 `./scripts/check-design.sh` 强制校验）+ **Impact** |
| `design.md` | 关键决策、否决方案、风险 |
| `tasks.md` | 实施 checklist（严禁把开 PR / 等 CI / 合入 / 真机手工验收写成复选框） |
| `specs/<capability>/spec.md` | spec **delta** —— `### ADDED Requirement: ...`、`### MODIFIED Requirement: ...`、`### REMOVED Requirement: ...` |

### 2. 实现与验证

随实现推进勾选 `tasks.md`。先改 `tests/TESTING.md` 与 `docs/zh/TESTING.md`
再补自动化测试，对新防线做变更敏感度校验（mutation sanity），push 前本地
跑通 `make check`。若涉及 `src/diting/companion/protocol/` 或共享 BLE/OUI
表，同步执行 `make sync-mobile` 验证 `../diting-mobile` 协议一致性。

### 3. 同 PR 归档

所有 `tasks.md` 勾完并校验通过后，**在同一个 PR 合入前完成归档**
（`./scripts/check-design.sh` 会拦截全部勾完但未归档的 change）：

```bash
npx --yes @fission-ai/openspec@2.2.0 archive <change-name> --yes
```

该命令会把 `ADDED` / `MODIFIED` / `REMOVED` delta 应用到权威规范
`openspec/specs/<capability>/spec.md`，并将变更目录移入
`openspec/changes/archive/<YYYY-MM-DD>-<change-name>/`。

### 4. PR、CI 与合入

用 `gh pr create --body-file <path>` 创建 PR，按模板填写 `## Surfaces`、
`## Regression Guard & Class-Wide Sweep`（修 bug 必填）与 `## Acceptance`。
必需 CI 全部绿灯后立即 `gh pr merge --squash --delete-branch` 并快进本地 `main`。

## Capability 与 change 的关系

- **Capability** = 长期存在的行为契约。落在
  `openspec/specs/<capability>/spec.md`。change 落地时它会更新，
  但不会"消失"。
- **Change** = 一个离散的工作单元。有起点（`proposal.md`）和终点
  （归档时的时间戳）。多个 change 可以反复修改同一个 capability。

当前所有 capability 索引在
[`openspec/README.md`](../../openspec/README.md)。

## 测试

三层，全部进 CI：

| 层 | 工具 | 位置 |
|---|---|---|
| 单元 | pytest | `tests/test_<module>.py` |
| TUI 烟雾 | pytest + Textual `app.run_test` | `tests/test_tui_smoke.py` |
| 快照回归 | `scripts/tui_snapshot.py --mode regression` | `snapshot-output/` |

`live_*` 类的快照场景（`--mode explore`）只能在真机上跑，不进 CI。

### 缺陷防控与举一反三（修 bug 强制纪律）

单点修掉表象不算收工。每次在迭代、评审或实机自检中发现既有缺陷时，必须走完四步：

1. **针对性回归测试 + 变更敏感度校验（Mutation Sanity）**：补最小可复现回归测试，并故意破坏一次修复点确认测试确实变红。
2. **举一反三同类排查（Class-Wide Sweep）**：提炼出根因模式（例如：漏处理某种权限态、无时区 ISO 时间比较、未转义 XML 属性、中文模式下漏翻译的 CLI 错误），在全仓（及跨端同源模块）检索同类调用点，把同类隐患一并修齐。
3. **参数化 / 不变量级防线**：把单点用例升级为参数化矩阵或结构不变量断言，让整类问题未来无法再回退。
4. **PR 与发版报告留痕**：在 PR 填写 `## Regression Guard & Class-Wide Sweep`，发版时汇总进结构化测试报告。

### 测试设计纪律

`tests/TESTING.md` 是 diting 的**权威测试方案**——每条自动化测
试都对应那份文档里的一行。改动测试面时的顺序：

1. 先改 `tests/TESTING.md`（英文版 + 中文镜像
   `docs/zh/TESTING.md`）——用文字描述新的 / 改的场景。
2. 把文字翻译成 pytest 用例。
3. 跑一遍看它失败，写产品代码，再跑一遍看它通过。

**只加测试不改 `tests/TESTING.md` 是文档化的 review 拦截项。**

### Spec ↔ test 映射

`openspec/specs/<name>/spec.md` 里的每个 capability 都有对应的
test 文件（或现有文件里的一节）。spec 加一个带 Scenario 的
Requirement 时，那个 Scenario 必须出现在测试里。反过来也是：测试
断言了任何 spec 里没有的行为是"信号"——要么这个行为值得起一个
spec（提一个 `openspec/changes/document-<capability>`），要么测试
过度规定了实现细节。

### push 前必跑的自测

PR 打开前严格按这个顺序：

```bash
uv run pytest                                                    # 0 失败
uv run python scripts/tui_snapshot.py --mode regression          # 0 断言失败
openspec validate --specs --strict                               # 15/15 通过
openspec validate <你的change> --strict                          # 当前 change 通过
```

任何一步红了，PR 就不要开。CI 会跑这四关；本地先跑省一轮 CI 反馈。

### 用 subagent 跑测试

`/opsx:test`（Claude Code slash 命令）把这一整套自测交给一个子
agent 去跑，结果以"通过/失败"摘要回到主线程，避免测试日志污染父
agent 的上下文。在测试时间长、或者你想让父 agent 一边等结果一边
干别的事时很有用。

## 本地常用命令

```bash
uv run pytest                                              # 完整单元 + 烟雾
uv run python scripts/tui_snapshot.py --mode regression    # 合成回归
uv run python scripts/tui_snapshot.py --mode explore       # 真机环境，/tui-audit
openspec validate --specs --strict                         # 校验 canonical specs
openspec list                                              # 在飞 changes
openspec view                                              # 仪表盘
```

## 开发者路径 vs 最终用户安装

到「能跑的 `diting`」一共两条路径，贡献者得清楚自己当下在跑哪条：

- **开发者路径**（本文档）。`git clone` + `uv sync` + `make helper`
  + `uv run diting`。会自动取仓库里的
  `helper/diting-tianer.app`（`find_helper()` 把它排在搜索顺序最前
  面）。在 diting 自身上迭代时永远走这条。
- **最终用户安装**。README 里的 curl-bash 一行命令（`install.sh`）
  下载 PyInstaller 冻结后的 binary + 一份 helper bundle 副本，分别
  落到 `~/.local/share/diting/` 和 `~/Library/Application Support/
  diting/`。用户拿到的就是这条。

两条路径在同机上互不干扰。最终用户路径的发版细节见
[`docs/RELEASE.md`](RELEASE.md)。

## CI 强制项

`.github/workflows/test.yml` 在每次 PR 与 push 到 `main` 时跑：

- **pytest** — Python 3.11 / 3.12 / 3.13 矩阵
- **regression** — `tui_snapshot.py --mode regression`，断言失败时
  上传 `snapshot-output/` 作为 artifact
- **spec-validation** — `openspec validate --specs --strict` 和
  active changes（如有）的 strict 校验

任何一项失败都不能 merge。

## PR 标准

PR 模板（`.github/pull_request_template.md`）会自动填上结构。
检查项：

- [ ] 分支名符合规范，且从最新 `main` 切出
- [ ] OpenSpec change 已建（`openspec/changes/<name>/` 含
  proposal / tasks / specs delta）
- [ ] `openspec validate <name> --strict` 本地通过
- [ ] 单元测试针对新行为补齐
- [ ] `tests/TESTING.md` 与 `docs/zh/TESTING.md` 同步更新
- [ ] `/opsx:test` 子 agent 跑过且全绿
- [ ] CI 全绿（pytest 矩阵 + regression + spec validation）
- [ ] README 与 `docs/zh/README.md` 同步更新（如果用户面变了）
- [ ] EN ↔ ZH parity 守住：`i18n.py` 改字串两边都改；
  `docs/*.md` 改了就改 `docs/zh/*.md`
- [ ] merge 后已 `/opsx:archive <name>`（CHANGELOG 不再每 PR 更新，
  见上面的 release-only 策略）

## 合并策略

- 默认 **squash merge**，commit 信息引用 change 名
- merge 后立刻删除远端分支
- 不允许 force-push 到 `main`

## CHANGELOG + 中英文双语文档

`CHANGELOG.md` 保留面向用户的发布说明（英文）。**自 v0.9.0 起，
本文件只在 cut 版本时维护**，不再每个 PR 都更新——
`openspec/changes/archive/` 已经记录了每个 change 的「what / why /
how」，CHANGELOG 的工作收窄为「release notes 派生稿」：

- 平时开发中，**不要在你的 PR 里加 `[Unreleased]` bullet**。
  OpenSpec proposal 的 `## What Changes` 段已经是该 PR 的标准记录。
- cut 版本时（`chore/release-vX.Y.Z` 分支），release PR 把上次
  tag 以来归档的 proposals 合并整理成单一 release 段
  （`### 新增` / `### 变更` / `### 修复` / `### 移除`），段标题
  写版本号 + 日期。
- 中文镜像 `docs/zh/CHANGELOG.md` 在 **release PR** 里同步（不是
  每个普通 PR）。

为什么这么改：以前每个 PR 都同步 CHANGELOG，跟 OpenSpec proposal
重复，维护成本叠加到每个 contributor 的每个 PR 上。Single source
of truth 是 archive；CHANGELOG 是它在 release 时刻的投影。

### 中英文双语规则（EN ↔ ZH parity）

中文受众是 diting 的一等公民；丢中文的 change 是不完整的。在
一个 PR 里：

- `i18n.py` 每改一个 EN 键，必须同时改对应的 ZH 值。
- `docs/<file>.md` 每改一次都要带 `docs/zh/<file>.md` 的对应改动
  （现有文件：`README.md`、`TESTING.md`、`HELPER.md`、
  `workflow.md`、…）。**自 v0.9.0 起 `CHANGELOG.md` 不在此列**——
  见上一节的「只在 release 时维护」策略。
- README 用户面 section 改动时，要同步改 `docs/zh/README.md`。
- 新加 help/basics 模态文案，必须 EN 源 + `_ZH` 同行落。文件结构
  让这一步很自然。

PR 模板的 "Docs" 段会让你确认 parity；目前 CI 不强制 lint，但
review 会拦。后续 `feature/lint-bilingual-parity` 可以把这步自
动化。

## 什么时候**不**走 OpenSpec 流程

- 纯 CHANGELOG / README / 截图修改 → `chore/` 分支即可，不需要
  `openspec/changes/` 条目。
- 紧急修复挂掉的 CI → `fix/` 分支，先把 build 救绿；如果这次
  fix 编码了一个值得保留的契约，事后再补一个
  `document-<capability>` change。
- `/tmp/` 下的实验脚本、`scripts/<name>_spike.py` —— 那些不是
  契约。如果实验毕业成正式能力，再补正式 capability + spec。
