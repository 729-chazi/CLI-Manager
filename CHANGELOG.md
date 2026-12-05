# Changelog

All notable changes to **CLI Manager** are documented in this file.

## [1.0.0] - 2026-12-05

### Added
- **启动台卡片视图 + 专业列表双视图切换（`⌘1` / `⌘2`）**：默认提供类似 Mac 启动台的圆角工具卡片（按工具类别自动匹配图标与渐变色），一键切换到 8 列可排序专业表格。
- **一键全部升级（`⇧⌘U`）**：新增 `POST /api/update-all` 与串行队列执行、单包失败隔离、实时进度条与 10 分钟进程组看门狗超时保护。
- **右侧详情渐进披露**：新增「在终端怎么用（一键复制 `--help`）」卡片与可记忆展开状态的「开发者技术细节」折叠面板。
- **多生态全量支持**：支持 Homebrew、npm（含自定义 `--prefix`）、pip（含 venv）、uv、Cargo、Go、Ruby Gem 与 GitHub Release（SHA-256 校验）。
- **问题诊断与一键修复**：支持「未启用（不在 PATH）」一键创建 `~/.local/bin` 软链、「失效链接」一键清理、版本冲突（同名遮挡）高亮与批量探测缺失版本。
- **快速构建脚本与 CI**：`build_app.sh` 默认按本机原生架构编译（支持 `--universal` 构建双架构包）；新增单元测试与 GitHub Actions CI。

### Fixed
- 修复从 macOS `.app` 启动时因 `launchd` 极简 `PATH` 导致 `npm` / `brew` 等包管理器报 `[Errno 2] No such file or directory` 的问题。
- 修复 `cargo` 卸载命令误用 `cargo remove`（应为 `cargo uninstall`）以及 `pip3 uninstall` 传入非法 `--user` 参数的问题。
- 三端同步修复 SemVer 2.0.0 预发布版本数字标识符与字母标识符优先级反转问题。
- 修复错误横幅未渲染重试按钮、单工具探测版本后界面未刷新、以及并发变更任务缺少服务端原子互斥等问题。
