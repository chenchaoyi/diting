<sub>[English](../RELEASE.md) · **中文**</sub>

# 发布 diting

如何切出新版本、完成云端 Apple 公证、自动更新 `chenchaoyi/homebrew-tap`，并通过短链安装器（`ccy.pub` / `ccy.dev`）与 GitHub Releases 交付给用户。

> **英文版镜像**：[`docs/RELEASE.md`](../RELEASE.md)。任何一边的修改都必须
> 在同一个 PR 里同步另一边。

## 发布产物与分发渠道

推送 `vX.Y.Z` Git 标签会自动触发 `.github/workflows/release.yml`，产出并同步：

| 产物 / 渠道 | 构建与更新方 | 消费方 |
|---|---|---|
| `diting-X.Y.Z-darwin-arm64.tar.gz` | `macos-15` runner（原生 arm64 + 已公证 universal2 `diting.app`） | Apple Silicon 上的 `install.sh` 与 Homebrew Cask |
| `diting-X.Y.Z-darwin-x86_64.tar.gz` | `macos-15` runner 上 Rosetta 2（`arch -x86_64` + 同一份 universal2 `diting.app`） | Intel Mac 上的 `install.sh` 与 Homebrew Cask |
| `SHASUMS256.txt`（及 `.sha256`） | `release.yml` 原子校验汇总步 | `install.sh` SHA-256 强校验与 Homebrew Cask 渲染 |
| `chenchaoyi/homebrew-tap`（`Casks/diting.rb`） | `scripts/render_homebrew_cask.py` + `HOMEBREW_TAP_TOKEN` 自动推送 | `brew install --cask chenchaoyi/tap/diting` 与 `diting update` |
| `https://ccy.pub/diting/install` 与 `https://ccy.dev/diting/install` | 部署在 `ccy.pub`（国内边缘）与 `ccy.dev`（Cloudflare 全球）的溯源锁定版 `install.sh` | 一行 `curl -fsSL ... \| bash` 安装与独立安装态 `diting update` |

双架构归档在同一个 `macos-15` 任务内完成：universal2 `diting.app` 只编译、Developer ID 签名、Apple 公证并装订票据**一次**，随后复用到两份 tarball 中，保证双架构包内的 `.app` 签名完全一致：

```
diting-X.Y.Z/
├── bin/diting             # 相对软链 → ../libexec/diting/diting
├── libexec/diting/        # PyInstaller --onedir 独立二进制（已 Developer ID 签名并公证）
│   ├── diting
│   └── _internal/
└── share/diting.app/      # universal2 菜单栏与 macOS TCC 权限包（已 Developer ID 签名、公证并装订票据）
```

## Developer ID 签名与 Apple 官方公证

- **本地打包（`helper/build.sh` 与 `scripts/package_release.sh`）**：`scripts/resolve_sign_id.py` 自动探测钥匙串中的 `"Developer ID Application: ..."` 证书，以 Hardened Runtime（`--options runtime --timestamp`）配合 `helper/diting.entitlements` 与 `scripts/pyinstaller.entitlements` 由内向外逐层签名。签名锚定在固定开发者团队标识（`Team 2337SY8FRT`）后，macOS 定位、蓝牙、摄像头、通知四项 TCC 权限在版本升级后**永久保留，不再重复弹窗**。无证书的开源贡献者机器可传 `DITING_ALLOW_ADHOC=1` 或自动回退至 ad-hoc 签名。
- **GitHub Actions 云端自动签名、公证与 Tap 推版**：`chenchaoyi/diting` 仓库已配置 6 个 Secret 驱动全自动闭环：
  - `MACOS_CERT_P12`（base64 编码的 Developer ID `.p12` 证书）
  - `MACOS_CERT_PASSWORD`（`.p12` 导入密码）
  - `MACOS_NOTARY_KEY_P8`（base64 编码的 App Store Connect API `.p8` 私钥）
  - `MACOS_NOTARY_KEY_ID`（App Store Connect Key ID）
  - `MACOS_NOTARY_ISSUER`（App Store Connect Issuer UUID）
  - `HOMEBREW_TAP_TOKEN`（对 `chenchaoyi/homebrew-tap` 具备 `contents:write` 权限的 PAT）

## Homebrew Tap 与短链安装入口维护

- **Homebrew Tap（`chenchaoyi/homebrew-tap`）**：每次推送正式 `v*` tag 时由 CI 自动提交并推送新版 `Casks/diting.rb`（带 `-` 的预发布 tag 自动跳过）。本地可用 `brew style Casks/diting.rb` 与 `brew info --cask chenchaoyi/tap/diting` 校验。
- **短链安装器（`ccy.pub` 与 `ccy.dev`）**：`install.sh` 在运行时动态解析最新 GitHub Release，因此未修改 `install.sh` 的常规版本发布**无需**重新部署站点。仅当 `main` 分支上的 `install.sh` 发生变更时，在 `chenchaoyi/ccy.dev` 仓库运行 `node scripts/sync-diting-installer.mjs /path/to/diting <40位commit>` 同步静态副本并部署双站（`npm run deploy` + `./scripts/deploy-cn.sh`）。

## 标准发版步骤

> **端到端全自动执行**：当本地与 CI 门禁全绿时，Agent 直接端到端执行以下全部发版步骤，无需中途停顿等待人工确认（若 `relay/src/` 或 `relay/migrations/` 有变更则同步部署 `relay/`，若 `install.sh` 有变更则同步更新 `ccy.dev`/`ccy.pub`），并严格沿用既有访问与受众策略。

1. **准备发版 PR（`chore/release-vX.Y.Z`）。**
   - 修改 `pyproject.toml` 中的 `version = "X.Y.Z"` 并执行 `uv sync` 更新 `uv.lock`；
   - 根据 `openspec/changes/archive/` 中自上次 tag 以来归档的提案，同步整理 `CHANGELOG.md` 与 `docs/zh/CHANGELOG.md`（按「新增 / 变更 / 修复 / 移除」分组）；
   - 本地跑通 `make check`，开 PR 待 CI 全绿后 squash 合入 `main`。

2. **打标签并推送。**
   ```bash
   git checkout main && git pull --ff-only
   git tag -a vX.Y.Z -m "diting vX.Y.Z"
   git push origin vX.Y.Z
   ```

3. **盯紧 `.github/workflows/release.yml` 跑完。**
   ```bash
   gh run watch --exit-status
   ```
   确认 `verify-linux` 与 `build`（含 Developer ID 证书导入、universal2 `diting.app` 公证装订、双架构打包、`SHASUMS256.txt` 上传及 `Publish Homebrew cask to chenchaoyi/homebrew-tap`）全部绿灯。

4. **实机验证公证票据与升级冒烟。**
   ```bash
   curl -fsSL https://ccy.pub/diting/install | bash   # 海外可用 https://ccy.dev/diting/install
   codesign --verify --strict --verbose=2 "$HOME/Library/Application Support/diting/diting.app"
   xcrun stapler validate "$HOME/Library/Application Support/diting/diting.app"
   spctl -a -vvv "$HOME/Library/Application Support/diting/diting.app"   # 预期：accepted / source=Notarized Developer ID
   diting --version
   diting setup --json
   diting status --json
   diting daemon status --json
   ```

5. **发布 GitHub Release 说明与结构化发版测试报告（强制门禁）。**
   每次发版（Desktop `vX.Y.Z`、Relay 生产部署或联动 Mobile 发版）都**必须**按以下固定模板输出完整测试报告：

   ```markdown
   ## 发版测试报告 — vX.Y.Z

   ### 1. 核心结论
   - **发版判定**：GO / NO-GO
   - **版本 / Commit / Tag**：`vX.Y.Z`（`<sha>`）
   - **已验证产物**：arm64 tarball（`sha256`）、x86_64 tarball（`sha256`）、已公证 universal2 `diting.app`、Homebrew Tap 提交号、Relay Version ID（若本次部署）
   - **已知限制 / 未覆盖边界**：（如物理 Intel 真机、全新 iPhone 首次安装弹窗等，须诚实声明）

   ### 2. 变更与风险矩阵
   | PR / OpenSpec | 受影响端面 | 风险等级 | 缓解与防线 |
   |---|---|---|---|

   ### 3. 测试用例与同类防回归清单
   - **新增/变更能力用例**：测试文件与用例名（对应 `tests/TESTING.md`）
   - **本次发现的既有缺陷 → 防控用例与举一反三同类排查**：
     | 发现的问题 | 根因模式 | 针对性回归用例（+ 变更敏感度验证） | 举一反三排查范围与参数化/不变量防线 |
     |---|---|---|---|

   ### 4. 可复现执行证据
   | 检查项 | 执行命令 / CI Run | 结果与通过数 | 执行时间 |
   |---|---|---|---|
   | 静态检查 + 设计/OpenSpec 门禁 | `make design-check && make lint` | PASS | YYYY-MM-DD HH:MM |
   | Python 全量单测（EN + ZH） | `make test-all` | X passed, 0 failed | YYYY-MM-DD HH:MM |
   | Relay Worker 单测 | `make relay-test` | X passed, 0 failed | YYYY-MM-DD HH:MM |
   | TUI 回归快照 | `make test-system` | 16/16 场景，48/48 断言 | YYYY-MM-DD HH:MM |
   | 跨仓协议一致（若变更） | `make sync-mobile-check` | 0 文件漂移 | YYYY-MM-DD HH:MM |
   | CI 发版与 Apple 公证流水线 | GitHub Actions Run `#<id>` | success（`Notarized Developer ID`） | YYYY-MM-DD HH:MM |
   | 安装后实机冒烟 | 已安装 `diting --version`、`spctl`、`setup --json`、`status`、`scan`、`checkup`、`report`、`daemon status` | PASS | YYYY-MM-DD HH:MM |
   ```

## 手动与预发布干跑

- **云端干跑（`workflow_dispatch`）**：在 GitHub **Actions → release → Run workflow** 填入 `version = v3.2.0-rc1`，产物仅上传为 workflow artifact，不会创建正式 Release，也不会推送到 `chenchaoyi/homebrew-tap`。
- **本地 arm64 打包干跑**：
  ```bash
  uv sync --group release
  bash scripts/package_release.sh 3.2.0-rc1
  # 产出 dist/diting-3.2.0-rc1-darwin-arm64.tar.gz
  ```

## 常见发版故障排查

- **PyInstaller 漏收新增的 PyObjC 框架。** 在 `scripts/build_frozen.py` 中补充 `--collect-all pyobjc_framework_<Name>`，并直接运行解包后的 `bin/diting status --json` 验证冷启动。
- **Apple `notarytool` 公证被拒。** 用 `xcrun notarytool log <submission-id> --key ...` 拉取苹果公证明细 JSON；必须确保 `diting.app` 与 `libexec/diting/_internal/` 内每一个 Mach-O 可执行文件、`.dylib` 与 `.so` 均启用了 Hardened Runtime（`--options runtime`）与安全时间戳（`--timestamp`）。
- **本地源码编译后提示重新授予定位/蓝牙，而正式版升级不弹。** 若本地机器未安装 Developer ID 证书而回退到 ad-hoc 签名（`codesign -s -`），每次重编都会改变 `cdhash` 从而使旧 TCC 记录失效；执行一次 `diting setup` 即可恢复。
- **已安装版本扫不到 BSSID 而 `uv run diting` 正常（macOS 26 LaunchServices 归属机制）。** macOS 26 上终端直接 `exec` 的子进程不继承 `.app` 的定位授权，必须走 `helper/Sources/diting-tianer/WiFiScan.swift` 内的 `/usr/bin/open` 外层/内层拆分。验证命令：
  ```bash
  "$HOME/Library/Application Support/diting/diting.app/Contents/MacOS/diting-app" scan \
    | python3 -c "import sys,json;n=json.load(sys.stdin)['networks'];print('with_bssid=',sum(1 for r in n if r.get('bssid')))"
  ```
  周围存在 Wi-Fi 热点时必须输出 `with_bssid= >0`。
