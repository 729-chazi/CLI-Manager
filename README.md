# CLI Manager

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![macOS 14+](https://img.shields.io/badge/macOS-14.0%2B-blue.svg)](#快速开始)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B%20Stdlib%20Only-3776AB.svg)](#项目结构)
[![SwiftUI](https://img.shields.io/badge/SwiftUI-Native%20macOS-F05138.svg)](#快速开始)

**像 Mac 启动台一样直观的本机命令行工具管理面板 —— 小白看得懂、点得动，开发者也用得顺手。**

自动盘点 Mac 上所有可执行 CLI 工具，识别每个工具**由谁安装**（Homebrew / npm / pip / uv / Cargo / Go / Ruby Gem / 手工 / 系统自带）、**当前版本**、**是否有新版**，支持**一键全部升级**、**一键启用未在 PATH 中的工具**、**清理失效软链**与**安全卸载**。

后端纯 Python 标准库实现（零第三方依赖），前端提供 **SwiftUI 原生 macOS 应用** 与 **Web 面板** 两套界面。

---

## 核心特性

### 1. 双视图自由切换（小白友好 + 开发者高效）
- **启动台卡片视图（默认，`⌘1`）**：类似 Mac 启动台 / App Store 的圆角工具卡片，按工具类别自动匹配图标与配色、大白话中文用途说明、清晰版本状态，以及卡片右下角一键「升级 / 一键启用 / 清理」按钮。
- **专业列表视图（`⌘2`）**：完整的 8 列可排序表格（包/命令、说明、当前版本、可升级至、占用空间、用过次数、来源、路径），支持展开包内子命令树与右键菜单。
- **右侧详情渐进披露**：默认展示工具用途、一键操作与「在终端怎么用（一键复制 `<cmd> --help`）」；展开「开发者技术细节」即可查看完整元数据、磁盘占用、Shell 历史使用次数及每个二进制的真实路径。

### 2. 全生态盘点与包归属识别
直接读取各包管理器本地元数据判断归属与版本，**不在批量扫描时盲目执行 `--version`**（避免拉起浏览器或产生副作用）：
- **Homebrew**：解析 `Cellar/<formula>/<version>`
- **npm 全局（含自定义 `--prefix`）**：解析 `lib/node_modules/<pkg>/package.json`
- **pip（含系统、用户及虚拟环境 venv）**：解析 `site-packages/*.dist-info`
- **uv**：解析 `~/.local/share/uv/tools/`
- **Cargo (Rust)**：解析 `~/.cargo/.crates.toml`
- **Go**：通过 `go version -m` 解析 `~/go/bin` 模块信息
- **Ruby Gem**：解析 `~/.gem/ruby/*/gems`
- **手工安装与系统自带**：支持按需探测缺失版本并持久化缓存

### 3. 一键全部升级与问题诊断
- **一键全部升级（`⇧⌘U`）**：按序依次升级所有可升级工具，单包失败自动隔离不影响其余工具，内置 10 分钟进程组看门狗超时保护与实时终端日志。
- **未启用工具一键启用**：自动识别已安装但不在 `PATH` 中的工具，在 `~/.local/bin` 创建软链，无需手动编辑 `.zshrc`。
- **版本冲突与失效链接清理**：高亮 PATH 中的同名遮挡副本，支持一键清理已卸载软件遗留的失效符号链接。
- **重要度分层**：结合本机 Shell 历史（只读、不上传）自动区分「收藏 / 常用 / 我安装的 / 系统自带」。
- **内置 DoH 直连代理（`netproxy.py`）**：在 VPN TUN 模式返回 fake-IP DNS 时，通过 DoH 自动绕行直连官方源，且不修改系统任何代理或 DNS 配置。

---

## 快速开始

### 方式一：编译并安装原生 macOS 客户端（推荐，macOS 14+）

前置要求：macOS 14.0+、Xcode Command Line Tools（`xcode-select --install`）、Python 3.9+。

```bash
git clone https://github.com/729-chazi/CLI-Manager.git
cd CLI-Manager
./build_app.sh
```

脚本会自动绘制应用图标、编译本机原生架构客户端、打包内嵌 Python 后端、进行 ad-hoc 签名并安装到 `/Applications/CLI Manager.app`。

如需构建 `x86_64 + arm64` 通用二进制（Universal Binary）：

```bash
./build_app.sh --universal
```

### 方式二：直接运行 Web 面板

无需编译 Swift，零依赖直接启动：

```bash
python3 cli_manager.py
```

启动后自动打开 `http://127.0.0.1:8756/`。也可以双击 `启动 CLI Manager.command`。

常用命令行参数：

| 参数 | 说明 |
| --- | --- |
| `--port 9000` | 指定端口（默认 `8756`，`0` 表示自动分配空闲端口） |
| `--no-browser` | 不自动打开浏览器 |
| `--host 127.0.0.1` | 监听地址（默认仅监听本机回环；监听非本机地址需显式传 `--allow-remote`） |

---

## 快捷键（原生客户端）

| 快捷键 | 功能 |
| --- | --- |
| `⌘1` | 切换到「启动台卡片」视图 |
| `⌘2` | 切换到「专业列表」视图 |
| `⌘R` | 重新扫描本机 CLI |
| `⌘U` | 检查全部工具更新 |
| `⇧⌘U` | 一键全部升级 |
| `⇧⌘D` | 批量探测手工安装工具的缺失版本 |

---

## 项目结构

```text
CLI-Manager/
├── cli_manager.py          后端入口：扫描 → 启动本地 HTTP 服务
├── server.py               本地 JSON API 与安全校验、批量升级编排
├── scanner.py              全量 CLI 扫描、包管理器归属识别、Shell 历史统计
├── pkgmgr.py               版本查询（SemVer 2.0）、升级/卸载执行与超时看门狗
├── descriptions.py         660+ 常用工具中文说明库 + 元数据 / man 页解析
├── jobs.py                 线程安全异步任务队列与单锁原子互斥控制
├── netproxy.py             内置 DoH 直连代理（带 TTL 缓存，不改动系统代理）
├── native/
│   ├── CLI Manager.swift   SwiftUI 原生 macOS 客户端
│   └── makeicon.swift      CoreGraphics 图标生成器
├── web/                    同源 Web 界面（index.html / app.js / style.css）
├── tests/                  Python 核心逻辑单元测试（标准库 unittest）
└── build_app.sh            一键编译、打包、签名并安装至 /Applications
```

---

## 安全与隐私模型

- **100% 本地运行**：Shell 历史、工具清单、收藏与版本缓存仅保存在本机 `~/Library/Application Support/CLI Manager/`，不向任何第三方遥测服务器上传数据。
- **本机接口隔离**：默认仅监听 `127.0.0.1`，严格校验 `Host`、`Origin` 与同源自定义头 `X-CLI-Manager: 1`（阻止浏览器跨站请求与 DNS Rebinding）。
- **无 Shell 注入**：所有包管理器命令均通过 `argv` 数组（`shell=False`）执行，包名与模块路径均经过严格正则校验并拒绝前导 `-` 选项；升级/卸载接口仅允许操作当前扫描清单内已存在的工具。
- **校验和验证**：GitHub Release 渠道分发的工具会先核对官方 `checksums.txt` 的 SHA-256 哈希，并通过原子写入与旧版备份落盘。

更多安全细节与漏洞报告方式见 [SECURITY.md](SECURITY.md)。

---

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```

---

## 参与贡献

欢迎提交 Issue 或 Pull Request！详情请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
