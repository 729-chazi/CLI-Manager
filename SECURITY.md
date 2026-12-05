# Security Policy

## 设计安全边界

CLI Manager 会驱动本机包管理器（`brew`、`npm`、`pip3`、`uv`、`cargo`、`go`、`gem`）并读写用户目录下的快捷方式与缓存文件，因此采用以下纵深防御措施：

1. **回环地址监听**：默认仅绑定 `127.0.0.1`；绑定非回环地址必须显式传入 `--allow-remote`。
2. **防跨站与 DNS Rebinding**：所有 `/api/*` 请求校验 `Host`、`Origin` 与自定义请求头 `X-CLI-Manager: 1`。
3. **命令参数防护**：子进程均以 `shell=False` 的参数列表调用，包名/模块名经过正则白名单校验，禁止前导 `-`。
4. **清单白名单**：版本探测、访达定位、升级、批量升级与卸载接口均校验目标存在于当前扫描清单中。
5. **完整性校验**：通过 GitHub Release 下载的二进制必须先通过官方 SHA-256 校验和验证，且以 `O_EXCL | O_NOFOLLOW` 原子写入。

## 报告安全漏洞

如果你发现了潜在的安全问题（如本地提权、参数注入、跨站请求绕过、路径穿越等），请**不要**直接在公开 Issue 中披露利用细节。

请通过 GitHub Security Advisories（仓库页面 → **Security** → **Report a vulnerability**）私密提交，或联系维护者。我们会在确认问题后尽快修复并致谢。
