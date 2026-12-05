# 贡献指南 / Contributing to CLI Manager

感谢你对 **CLI Manager** 的关注！无论是修复 Bug、补充常用 CLI 的中文说明、支持新的包管理器，还是优化 macOS 界面体验，都非常欢迎。

## 本地开发环境

- **macOS 14.0+**（仅编译原生 SwiftUI 客户端时需要；纯后端与 Web 界面仅需 Python 3.9+）
- **Python 3.9+**（本项目不引入任何第三方 Python 依赖，仅使用标准库）
- **Xcode Command Line Tools**（提供 `swiftc`、`iconutil`、`codesign`）

## 常用命令

```bash
# 运行后端 + Web 界面
python3 cli_manager.py

# 运行核心单元测试
python3 -m unittest discover -s tests -v

# 编译并安装原生 macOS 客户端（本机原生架构，速度更快）
./build_app.sh

# 编译 Universal Binary（x86_64 + arm64）
./build_app.sh --universal
```

## 开发规范

1. **零第三方依赖原则**：Python 后端坚持仅使用标准库，保持开箱即用。
2. **安全第一**：
   - 任何外部命令调用必须使用 `argv` 列表（`shell=False`），禁止拼接 shell 字符串。
   - 涉及执行、升级、卸载或打开路径的 API 必须验证目标位于当前扫描清单内。
   - 变更类后台任务必须通过 `JobManager.create_if_idle()` 保证互斥。
3. **三端版本比较一致**：修改版本号比较逻辑时，请同步更新 `pkgmgr.py`、`native/CLI Manager.swift` 与 `web/app.js` 并在 `tests/test_core.py` 中补充测试。
4. **隐私卫生**：请勿在代码、注释或文档中提交个人路径、代理端口或凭证信息。

## 提交流程

1. Fork 本仓库并从 `main` 创建特性分支（如 `feat/xxx` 或 `fix/xxx`）。
2. 提交前确保 `python3 -m unittest discover -s tests -v` 全部通过；如修改了 Swift 代码，请确保 `./build_app.sh` 编译零错误。
3. 提交 Pull Request 并清晰描述改动原因、验证方式与界面截图（如有 UI 变动）。
