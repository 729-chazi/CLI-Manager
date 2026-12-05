#!/usr/bin/env python3
"""
descriptions — 给每个 CLI 一句「它是干什么的」。

来源按可信度和可读性排序：
  1. KNOWN        —— 手工维护的中文说明（覆盖常用工具，最易读）
  2. 包管理器元数据 —— npm 的 description / pip 的 Summary / brew 的 desc
  3. man 页        —— 从 /usr/share/man 的 NAME 段取英文原句
  4. 分类兜底      —— 按来源和形态给一句诚实的通用说明

man 页与 brew 的说明变化很慢，会缓存到磁盘；所有内容只在本机使用。
"""
import glob
import json
import os
import re
import uuid

CACHE_DIR = os.path.expanduser("~/Library/Application Support/CLI Manager")
CACHE_FILE = os.path.join(CACHE_DIR, "descriptions-cache.json")

# --------------------------------------------------------------------------
# 1. 手工维护的中文说明
# --------------------------------------------------------------------------

KNOWN = {
    # --- 文件与目录 ---
    "ls": "列出目录内容",
    "cp": "复制文件或目录",
    "mv": "移动或重命名文件",
    "rm": "删除文件或目录",
    "mkdir": "创建目录",
    "rmdir": "删除空目录",
    "ln": "创建硬链接或符号链接",
    "cat": "拼接文件内容并输出",
    "tac": "倒序输出文件内容",
    "head": "输出文件开头部分",
    "tail": "输出文件末尾部分（可实时跟随）",
    "cut": "按列或分隔符截取文本",
    "paste": "按列合并多个文件",
    "join": "按共同字段连接两个文件",
    "sort": "对文本行排序",
    "uniq": "去除相邻重复行",
    "wc": "统计行数、词数、字节数",
    "nl": "给文本行加编号",
    "fold": "按宽度折行",
    "fmt": "格式化文本段落",
    "column": "把文本排成表格",
    "expand": "把制表符展开为空格",
    "unexpand": "把空格转回制表符",
    "jot": "生成数字或字符串序列",
    "pr": "分页并加页眉页脚",
    "csplit": "按模式把文件切成多个",
    "split": "把大文件切成多个小文件",
    "diff": "比较两个文件的差异",
    "diff3": "三方文件比较",
    "diffstat": "统计 diff 的增删行数",
    "cmp": "逐字节比较两个文件",
    "comm": "按行比较两个已排序文件",
    "patch": "给文件打补丁",
    "sdiff": "并排显示两个文件的差异",
    "file": "判断文件类型",
    "stat": "显示文件详细属性",
    "touch": "创建文件或更新时间戳",
    "du": "统计目录占用空间",
    "df": "查看磁盘分区使用情况",
    "tree": "以树形结构展示目录",
    "find": "按条件递归查找文件",
    "xargs": "把输入转成命令参数批量执行",
    "mdfind": "Spotlight 全文检索",
    "mdls": "读取文件的元数据索引",
    "fd": "比 find 更好用的文件查找",
    "rg": "ripgrep：极速递归全文搜索",
    "bat": "带语法高亮的 cat",
    "exa": "彩色现代版 ls",
    "eza": "exa 的增强版",

    # --- 文本处理 ---
    "grep": "按模式搜索文本行",
    "egrep": "grep 的扩展正则版本",
    "fgrep": "按固定字符串搜索（等价 grep -F）",
    "sed": "流式文本编辑器（按行替换/删除）",
    "awk": "按列处理文本的编程语言",
    "tr": "转换或删除字符",
    "perl": "强大的文本处理编程语言",
    "python3": "Python 3 解释器",
    "python": "Python 解释器",
    "jq": "命令行 JSON 处理器",
    "yq": "命令行 YAML 处理器",
    "json_pp": "JSON 美化与校验",
    "xmllint": "XML 校验与格式化",
    "xmlstarlet": "用命令行编辑 XML",

    # --- 压缩归档 ---
    "tar": "打包与解包归档文件",
    "gzip": "gzip 压缩/解压",
    "gunzip": "解压 .gz 文件",
    "zcat": "输出 .gz 内容不解压",
    "zip": "创建 zip 压缩包",
    "unzip": "解压 zip 包",
    "bzip2": "bzip2 压缩/解压",
    "xz": "xz 压缩/解压",
    "zstd": "zstd 高压缩比压缩工具",
    "compress": "老式 .Z 压缩",
    "uncompress": "解压 .Z 文件",
    "cpio": "从归档流复制文件",
    "ditto": "macOS 推荐的复制/打包工具（保留元数据）",
    "xar": "macOS 归档格式打包工具",

    # --- 磁盘与系统 ---
    "diskutil": "管理磁盘、分区、镜像",
    "fsck": "检查并修复文件系统",
    "newfs": "创建文件系统",
    "hdiutil": "操作磁盘镜像（挂载/转换）",
    "bless": "设置启动卷",
    "mount": "挂载文件系统",
    "umount": "卸载文件系统",
    "fdisk": "磁盘分区工具（MBR）",
    "gpt": "GPT 分区工具",
    "disklabel": "磁盘分区标签工具",
    "pmset": "查看与设置电源管理策略",
    "powermetrics": "CPU/磁盘/网络功耗与频率的实时监控",
    "iostat": "磁盘 I/O 统计",
    "top": "实时进程与资源占用",
    "vm_stat": "虚拟内存统计",
    "memory_pressure": "查看内存压力",
    "sysctl": "查看与设置内核参数",
    "system_profiler": "输出本机硬件与软件详细配置",
    "sw_vers": "显示 macOS 版本信息",
    "softwareupdate": "命令行检查与安装系统更新",
    "pkgutil": "安装/查询 macOS 安装包",
    "defaults": "读写 macOS 偏好设置（plist）",
    "launchctl": "管理 launchd 服务与作业",
    "plutil": "查看与转换 plist 文件",
    "xattr": "读写文件的扩展属性",
    "codesign": "对二进制与包进行代码签名",
    "spctl": "查询 Gatekeeper 的准入评估",
    "security": "Keychain、证书与安全策略管理",
    "csrutil": "查看/修改系统完整性保护状态",
    "systemextensionsctl": "管理系统扩展",
    "profiles": "管理配置文件（MDM）",
    "nvram": "读写 NVRAM 变量",
    "scutil": "查询系统网络配置（含代理设置）",
    "networksetup": "配置网络服务与代理",
    "dscl": "目录服务（用户/组）命令行查询",
    "dseditgroup": "编辑目录服务中的用户组",
    "dsenableroot": "启用/禁用 root 账户",
    "sysdiagnose": "生成系统诊断报告",
    "swcutil": "查询软件更新目录状态",
    "dmesg": "查看内核环形缓冲区日志",
    "log": "查看系统统一日志",
    "syslog": "系统日志工具",
    "last": "查看最近的登录记录",
    "who": "显示当前登录用户",
    "w": "显示登录用户与当前操作",
    "uptime": "显示系统已运行时长",
    "date": "显示或设置日期时间",
    "cal": "显示日历",
    "uname": "显示内核与系统信息",
    "hostname": "显示或设置主机名",
    "hostid": "显示主机标识",
    "arch": "显示机器架构",
    "sysctl": "查看或设置内核参数",
    "nettop": "按进程查看网络流量",
    "networkQuality": "测速当前网络质量",
    "airport": "查看和操作 Wi-Fi",
    "ifconfig": "配置网络接口（已弃用）",
    "route": "查看或修改路由表",
    "netstat": "显示网络连接与路由统计",
    "arp": "查看/管理 ARP 缓存",
    "lsof": "列出打开文件的进程",
    "nettop": "实时网络流量监控",
    "fs_usage": "实时追踪文件系统操作",
    "opensnoop": "实时追踪 open 系统调用",
    "execsnoop": "实时追踪进程 exec 调用",
    "sample": "采样运行中进程的调用栈",
    "leaks": "检测进程内存泄漏",
    "heap": "查看堆内存分配历史",
    "malloc_history": "追踪 malloc 调用历史",
    "vmmap": "查看进程内存映射",
    "footprint": "查看进程内存占用构成",
    "sample": "对进程做性能采样",

    # --- 进程与作业 ---
    "ps": "查看进程列表",
    "kill": "向进程发送信号",
    "pkill": "按名称/属性终止进程",
    "killall": "按进程名终止进程",
    "nohup": "让命令在后台不受终端影响运行",
    "bg": "把前台作业放到后台",
    "fg": "把后台作业调到前台",
    "jobs": "列出当前 shell 的作业",
    "wait": "等待后台作业结束",
    "time": "统计命令的运行耗时",
    "nice": "以指定优先级运行命令",
    "renice": "调整运行中进程的优先级",
    "trap": "设置信号处理器",
    "sysadmin": "macOS 系统管理脚本工具",

    # --- 用户与权限 ---
    "whoami": "显示当前用户名",
    "id": "显示用户 ID 与所属组",
    "groups": "列出用户所属的组",
    "sudo": "以管理员权限执行命令",
    "su": "切换到其他用户",
    "chmod": "修改文件权限位",
    "chown": "修改文件所有者",
    "chgrp": "修改文件所属组",
    "chflags": "修改文件标志位",
    "umask": "查看或设置新建文件的默认权限",
    "install": "以指定权限安装文件",
    "visudo": "安全地编辑 sudoers",
    "passwd": "修改用户密码",

    # --- Shell 与环境 ---
    "bash": "GNU Bourne-again shell",
    "zsh": "Z shell（macOS 默认 shell）",
    "sh": "POSIX 命令解释器",
    "dash": "轻量 POSIX shell",
    "fish": "交互友好的现代 shell",
    "csh": "C shell",
    "ksh": "Korn shell",
    "tcsh": "增强版 C shell",
    "eval": "把参数当作命令执行",
    "exec": "替换当前进程执行命令",
    "alias": "定义命令别名",
    "unalias": "删除命令别名",
    "history": "查看历史命令",
    "export": "导出环境变量",
    "env": "在指定环境中运行命令 / 查看环境变量",
    "printenv": "打印环境变量",
    "set": "查看或设置 shell 变量",
    "unset": "删除 shell 变量",
    "which": "查找命令的完整路径",
    "whereis": "查找命令的源码与文档位置",
    "type": "说明命令将被如何解析",
    "ulimit": "查看/设置资源上限",
    "nice": "调整进程优先级",

    # --- 编辑器与文档 ---
    "vim": "Vi 增强版编辑器",
    "vi": "经典 vi 编辑器",
    "nano": "简单易用的终端编辑器",
    "emacs": "可扩展的编辑器",
    "ed": "经典行编辑器",
    "man": "查看命令手册",
    "apropos": "按关键词搜索手册条目",
    "whatis": "查询命令的简短说明",
    "help": "查看 shell 内置帮助",
    "less": "分页查看文本（可前后翻页）",
    "more": "简单分页查看",
    "most": "增强版分页查看器",

    # --- 网络与传输 ---
    "curl": "万能命令行 HTTP/FTP 客户端",
    "wget": "命令行下载工具",
    "ssh": "安全远程登录",
    "scp": "通过 SSH 复制文件",
    "sftp": "SSH 文件传输协议客户端",
    "rsync": "增量同步文件（本地或远程）",
    "ping": "测试主机连通性",
    "traceroute": "查看数据包到目标的路径",
    "dig": "DNS 查询（MX/TXT/NS 等）",
    "nslookup": "简单 DNS 查询",
    "host": "快速 DNS 查询",
    "whois": "查询域名注册信息",
    "nc": "netcat：读写 TCP/UDP 连接",
    "tcpdump": "抓包分析网络流量",
    "ssh-keygen": "生成 SSH 密钥对",
    "ssh-agent": "保存并代理 SSH 私钥",
    "ssh-add": "把密钥加入 ssh-agent",
    "ssh-copy-id": "把公钥复制到远端 authorized_keys",
    "ssh-keyscan": "扫描并收集远端主机公钥",
    "telnet": "明文远程登录（不安全）",
    "arp": "查看/管理 ARP 缓存",
    "networksetup": "配置网络接口与代理",
    "mDNSResponder": "系统的 mDNS/Bonjour 解析服务",
    "dns-sd": "发现局域网 Bonjour 服务",
    "curl-config": "查看 curl 的编译选项与可用特性",

    # --- 版本控制与协作 ---
    "git": "分布式版本控制",
    "gh": "GitHub 官方命令行工具",
    "glab": "GitLab 官方命令行工具",
    "svn": "Subversion 版本控制",
    "hg": "Mercurial 版本控制",

    # --- 语言运行时与包管理 ---
    "node": "Node.js JavaScript 运行时",
    "npm": "Node 包管理器",
    "npx": "从 npm 临时执行包里的命令",
    "pnpm": "快速、节省磁盘的 Node 包管理器",
    "yarn": "Facebook 的 Node 包管理器",
    "bun": "一体化 JS 运行时与工具链",
    "deno": "安全默认的 TypeScript/JavaScript 运行时",
    "pip3": "Python 3 包安装器",
    "pip": "Python 包安装器",
    "uv": "超快的 Python 包与环境管理器",
    "uvx": "用 uv 临时执行 Python 工具",
    "pipx": "把 Python 应用装到独立环境里",
    "poetry": "Python 依赖与打包管理",
    "pytest": "Python 测试框架",
    "ruff": "极速 Python 代码检查与格式化",
    "black": "Python 代码格式化",
    "flake8": "Python 代码风格检查",
    "mypy": "Python 静态类型检查",
    "go": "Go 语言工具链",
    "gofmt": "Go 源码格式化",
    "cargo": "Rust 包管理与构建",
    "rustc": "Rust 编译器",
    "ruby": "Ruby 语言解释器",
    "gem": "Ruby 包管理器",
    "bundler": "Ruby 依赖管理",
    "rake": "Ruby 任务构建工具",
    "irb": "Ruby 交互式解释器",
    "perl": "Perl 解释器",
    "cpan": "Perl 综合存档网络（CPAN）客户端",
    "php": "PHP 解释器",
    "composer": "PHP 依赖管理",
    "java": "Java 运行时",
    "javac": "Java 编译器",
    "javap": "反编译 Java 类文件",
    "javadoc": "生成 Java API 文档",
    "jar": "打包/解压 Java 归档",
    "jstack": "打印 Java 线程栈",
    "jmap": "打印 Java 堆信息",
    "jcmd": "向 JVM 发送诊断命令",
    "jfr": "Java Flight Recorder 性能分析",
    "jps": "列出运行的 Java 进程",
    "jshell": "Java 交互式 REPL",
    "mvn": "Maven 项目构建工具",
    "gradle": "Gradle 构建工具",
    "kotlin": "Kotlin 编译器",
    "swift": "Swift 编译器与解释器",
    "swiftc": "Swift 编译器前端",
    "xcrun": "在 Xcode 工具链中运行命令",
    "xcodebuild": "命令行驱动 Xcode 构建",
    "xcode-select": "切换当前 Xcode 与开发目录",
    "swiftlint": "Swift 代码风格检查",
    "swiftformat": "Swift 代码格式化",
    "clang": "LLVM C/C++ 编译器",
    "clang++": "LLVM C++ 编译器",
    "gcc": "GNU C 编译器",
    "g++": "GNU C++ 编译器",
    "cc": "C 编译器（通常是 clang 的软链）",
    "cpp": "C++ 编译器（通常是 clang++ 的软链）",
    "make": "按 Makefile 构建",
    "cmake": "跨平台构建系统生成器",
    "ninja": "高性能构建执行器",
    "ld": "链接器",
    "nm": "列出符号",
    "otool": "查看 Mach-O 二进制结构",
    "lipo": "合并/拆分多架构二进制",
    "install_name_tool": "修改 Mach-O 的安装名与 rpath",
    "strip": "移除符号表减小体积",
    "ldid": "为二进制添加代码签名",

    # --- 容器与云 ---
    "docker": "容器运行时与镜像管理",
    "podman": "无守护进程的容器引擎",
    "kubectl": "Kubernetes 集群管理",
    "helm": "Kubernetes 包管理器",
    "terraform": "基础设施即代码",
    "ansible": "自动化配置管理",
    "vagrant": "可复现的开发环境",
    "aws": "AWS 官方命令行",
    "gcloud": "Google Cloud 官方命令行",
    "az": "Azure 官方命令行",

    # --- 终端体验 ---
    "htop": "交互式进程监控",
    "btop": "更漂亮的系统监控",
    "neofetch": "显示系统信息与 ASCII 徽标",
    "fastfetch": "neofetch 的高性能替代",
    "tldr": "社区维护的简洁命令示例",
    "fzf": "模糊查找器（命令行模糊选择）",
    "zoxide": " smarter 的 cd（自动学习常用目录）",
    "watch": "定时重复执行命令",
    "tput": "查询终端能力",
    "clear": "清屏",
    "say": "语音朗读文本",
    "caffeinate": "阻止机器休眠",
    "open": "用默认应用打开文件/网址",
    "pbcopy": "复制标准输入到剪贴板",
    "pbpaste": "输出剪贴板内容",
    "osascript": "用 AppleScript 控制系统和应用",
    "osacompile": "编译 AppleScript",
    "automator": "自动化工作流工具",
    "shortcuts": "运行快捷指令",
    "mdfind": "Spotlight 检索",
    "qlmanage": "生成文件缩略图 / 快速查看预览",
    "screencapture": "截屏",
    "sips": "图像尺寸与格式转换",
    "iconutil": "生成 .icns 图标包",
    "afplay": "播放音频文件",
    "afconvert": "音频格式转换",
    "afinfo": "查看音频文件信息",
    "say": "朗读文本",

    # --- 音视频 ---
    "ffmpeg": "音视频转码、剪辑、合成",
    "ffprobe": "读取音视频流的编码与时长信息",
    "ffplay": "简易音视频播放器",
    "yt-dlp": "下载各站点的视频与音频",
    "sox": "命令行音频处理",
    "convert": "ImageMagick 图像转换",
    "magick": "ImageMagick 7 图像处理",
    "exiftool": "读写图片/视频元数据",
    "mpv": "轻量高性能播放器",

    # --- macOS 专项工具 ---
    "clangd": "C/C++ 语言服务器",
    "sdef": "查看应用的 AppleScript 字典",
    "mdfind": "Spotlight 索引查询",
    "codesign_allocate": "为旧式代码签名分配空间",
    "security": "Keychain 与证书管理",
    "keychain-access": "查看钥匙串条目",
    "keytool": "管理 Java 密钥库与证书",
    "certtool": "管理证书与配置文件",
    "systemsetup": "系统设置（需管理员权限）",
    "systemkeychain": "系统钥匙串管理",
    "tccutil": "管理隐私与权限授权",
    "sqlite3": "命令行 SQLite 数据库",
    "opensnoop": "追踪 open 调用",
    "nm": "列出目标文件的符号",
    "strings": "提取可执行文件里的可读字符串",
    "otool": "查看 Mach-O 结构与依赖",
    "size": "显示目标文件各段大小",
    "dwarfdump": "解析 DWARF 调试信息",
    "atos": "用地址换算回符号名",
    "atos": "地址转符号",
    "sample": "性能采样",
    "leaks": "内存泄漏检测",
    "vmmap": "进程内存布局",
    "class-dump": "Objective-C 类信息导出",
    "fs_usage": "文件系统调用实时追踪",
    "thermalpressure": "查看热压力",
    "powermetrics": "功耗与频率监控",
    "networkQuality": "网络质量测试",

    # --- 本机实际装着的 ---
    "brew": "Homebrew：macOS 包管理器",
    "asc": "App Store Connect 官方命令行工具（版本、构建、TestFlight、审核等）",
    "bsk": "浏览器自动化 CLI（驱动本机浏览器执行网页任务）",
    "dsh": "本地开发用的小型服务启动脚本",
    "westock": "本地 WebSocket 调试/回显服务",
    "nodetest": "Node 运行时的快速冒烟测试脚本",
    "kimi": "Kimi Code 编程助手命令行",
    "mcode-tools": "MiniMax Code 工具集（多模态生成、应用发现）",
    "jev-ask": "JEV 工作流提问/查询命令",
    "deveco": "DevEco 工具链命令行",
    "devecocli": "DevEco CLI：鸿蒙应用构建与部署",
    "xcodebuildmcp": "让 AI 通过 MCP 驱动 xcodebuild 的工具",
    "agent-browser": "供 AI 使用的浏览器自动化 CLI",
    "agent-desktop": "供 AI 使用的桌面自动化 CLI",
    "opencli": "把任意网站变成可被 AI 调用的 CLI",
    "figma-developer-mcp": "通过 MCP 读取 Figma 设计稿",
    "xhs-mcp": "小红书相关的 MCP 服务",
    "aliyun": "阿里云官方命令行工具",
    "cloudflared": "Cloudflare Tunnel 内网穿透客户端",
    "cliclick": "模拟鼠标点击与键盘输入",
    "applesimutils": "模拟 iOS 设备状态（位置、方向等）",
    "xcodegen": "由 YAML 生成 Xcode 工程文件",
    "idb": "Facebook 的 iOS 调试器命令行",
    "avdmanager": "Android 虚拟设备管理器",
    "sdkmanager": "Android SDK 组件管理",
    "adb": "Android 调试桥：与安卓设备/模拟器通信",
    "emulator": "启动 Android 模拟器",
    "fastboot": "Android 引导模式刷机工具",
    "mke2fs": "创建 ext 文件系统镜像",
    "mksdcard": "创建 Android SD 卡镜像",
    "qemu-img": "QEMU 磁盘镜像操作",
    "uv": "超快的 Python 包与环境管理器（Rust 编写）",
    "uvx": "用 uv 临时运行 Python 工具",
    "go": "Go 语言工具链",
    "ffmpeg": "音视频转码与剪辑",
    "svt-av1": "SVT-AV1 编码器（libaom / x265 之外）",
    "xmllint": "XML 校验与格式化",
    "curl": "命令行 HTTP 客户端",
    "openssl": "TLS/SSL 与加密工具箱",
    "c_rehash": "为 openssl 建立证书哈希链接",
    "xz": "xz 压缩工具",
    "x265": "H.265/HEVC 视频编码器",
    "x264": "H.264/AVC 视频编码器",
    "dav1d": "AV1 视频解码器",
    "libvmaf": "视频质量评估（VMAF）",
    "sdl2-compat": "SDL2 兼容层",
    "sdl3": "Simple DirectMedia Layer 3",
    "ca-certificates": "一组常用的根证书",
    "go": "Go 语言工具链",
    "applesimutils": "控制 iOS 模拟器状态",
    "cliclick": "模拟鼠标键盘输入",
}


# 补充：扫描时发现的、上面还没收录的常用工具
KNOWN_EXTRA = {
    # --- Xcode / iOS 工具链 ---
    "actool": "编译 iOS/macOS 界面资源（Asset Catalog）",
    "assetutil": "读取和转换 Asset Catalog 资源",
    "ibtool": "编译 macOS/iOS 的 Interface Builder 文件",
    "iprofiler": "旧版 Instruments 性能剖析工具",
    "xctrace": "Instruments 的命令行入口（性能剖析与系统跟踪）",
    "dsymutil": "为二进制生成/处理 dSYM 调试符号",
    "atos": "把崩溃地址换算回源码函数名",
    "profgen": "生成 instruments 的采样配置文件",
    "swift-inspect": "检查 Swift 运行时类型信息",
    "sourcekit-lsp": "Swift 的 LSP 语言服务",
    "xcdebug": "切换 Xcode 调试与发布构建模式",
    "xed": "Xcode 自带的轻量文本编辑器",
    "xcstrings": "管理 Xcode 的字符串本地化目录",
    "safaridriver": "Safari 的 WebDriver，用于自动化测试",
    "simctl": "管理 iOS 模拟器（设备、截图、启动 App）",
    "xcresulttool": "解析 Xcode 的 .xcresult 测试报告",
    "xcodebuild": "命令行驱动 Xcode 完成编译、打包与测试",

    # --- 编译器与构建 ---
    "flex": "生成词法分析器（fast scanner 工具）",
    "bison": "生成语法分析器（LALR 解析器生成器）",
    "lex": "flex 的传统名字",
    "yacc": "yacc 语法分析器生成器",
    "m4": "GNU M4 宏处理器",
    "gm4": "macOS 自带的 M4 宏处理器",
    "indent": "GNU indent：格式化 C/C++ 源码缩进",
    "gcov": "生成 C/C++ 覆盖率报告",
    "gperf": "生成完美哈希函数",
    "libtool": "GNU libtool：构建可移植的共享库",
    "ranlib": "为静态库生成索引",
    "ar": "创建/维护静态库（归档）",
    "objdump": "查看目标文件的符号与节信息",
    "lldb": "LLVM 调试器",
    "llvm-gcc": "LLVM 的 C 编译器前端",
    "llvm-g++": "LLVM 的 C++ 编译器前端",
    "corepack": "管理 Yarn/pnpm 等包管理器的版本",
    "c++filt": "还原 C++ 修饰后的符号名",
    "c89": "检查 C 代码是否符合 C89 标准",
    "c99": "检查 C 代码是否符合 C99 标准",
    "ctags": "为源码生成符号索引（跳转定义用）",
    "indent": "格式化 C 源码",
    "gprof": "GNU 性能剖析工具",
    "pack200": "Java 类文件压缩工具（已废弃）",

    # --- 系统与运维 ---
    "screen": "终端复用器：在一个会话里跑多个终端",
    "script": "记录终端会话为文件",
    "expect": "按脚本自动与交互式程序对话",
    "fping": "批量 ping，按主机列出响应",
    "fuser": "查出占用某个文件/端口的进程",
    "hash": "shell 内建：记住命令的路径",
    "read": "shell 内建：从标准输入读入一行",
    "link": "创建硬链接",
    "col": "过滤退格与换行，用于对齐输出",
    "csplit": "按模式把文件切成多块",
    "pax": "POSIX 归档工具（tar 的替代）",
    "uuencode": "把二进制编码成可传输的文本",
    "uudecode": "解码 uuencode 文本",
    "uuencode": "二进制转文本编码",
    "uupick": "从 uuencode 文件中提取文件",
    "uusched": "uuencode 的调度辅助",
    "unzipsfx": "自解压 zip 归档工具",
    "zipgrep": "在 zip 包内搜索文本",
    "zipinfo": "查看 zip 包内的文件清单",
    "zipnote": "编辑 zip 包的注释",
    "zipsplit": "把 zip 包拆分成多个小包",
    "shasum": "计算文件的 SHA 校验和",
    "sum": "计算 BSD 风格的校验和",
    "sum": "计算文件校验和",
    "tidy": "整理与校验 HTML/XML",
    "tidy_changelog": "规范化 changelog 格式",
    "xmlcatalog": "管理 XML 目录（catalog）",
    "xsltproc": "用 XSLT 转换 XML",
    "xml2man": "把 XML 文档转成 man 手册",
    "xpath": "用 XPath 查询 XML 节点",
    "nsupdate": "DNS 动态更新",
    "delv": "DNS 调试查询工具",
    "hostinfo": "查询主机名与 DNS 解析",
    "hostid": "显示主机标识符",
    "nettop": "按进程实时查看网络流量",
    "iptab": "查看 IP 转发表",
    "ipcount": "统计 IP 分片",
    "objdump": "反汇编查看目标文件",
    "fdisk": "MBR 磁盘分区工具",
    "gpt": "GPT 分区表工具",
    "disklabel": "磁盘分区标签工具",
    "newfs_fskit": "用 FileSystemKit 创建新文件系统",
    "fsck_fskit": "用 FileSystemKit 检查文件系统",
    "fsck_exfat": "检查/修复 exFAT 文件系统",
    "newfs_exfat": "创建 exFAT 文件系统",
    "newfs_apfs": "创建 APFS 文件系统",
    "fsck_apfs": "检查/修复 APFS",
    "fsck_msdos": "检查/修复 FAT 文件系统",
    "newfs_msdos": "创建 FAT 文件系统",
    "newfs_udf": "创建 UDF 文件系统",
    "fsck_udf": "检查/修复 UDF 文件系统",
    "newfs_hfs": "创建 HFS+ 文件系统",
    "fsck_hfs": "检查/修复 HFS+",
    "mount_acfs": "挂载 Apple 文件系统（AFP 的后继）",
    "mount_devfs": "挂载设备节点文件系统",
    "make_f2fs": "创建 F2FS 文件系统镜像",
    "mksdcard": "创建 Android SD 卡镜像",
    "qemu-img": "QEMU 磁盘镜像创建与转换",
    "emulator-check": "检查 Android 模拟器状态",
    "netsimd": "iOS 模拟器的网络守护进程",
    "agentxtrap": "模拟器代理诊断工具",
    "screenshot2": "截取模拟器或设备屏幕",
    "dsim": "iOS 设备模拟器工具",
    "iloktool": "iLok 授权管理工具",

    # --- 网络与安全 ---
    "git-credential-osxkeychain": "把 Git 凭据存进 macOS 钥匙串",
    "git-receive-pack": "Git 仓库接收端（服务端用）",
    "git-upload-pack": "Git 仓库上传端（服务端用）",
    "git-shell": "Git 专用的受限 shell",
    "git-shell": "只允许 git 操作的受限登录 shell",
    "slapacl": "LDAP 访问控制列表管理",
    "slapadd": "向 LDAP 目录添加条目",
    "slapauth": "测试 LDAP 绑定",
    "slapcat": "导出 LDAP 目录条目",
    "slapconfig": "查看 OpenLDAP 配置",
    "slapdn": "LDAP 规范形式转换",
    "slappasswd": "设置 LDAP 条目密码",
    "slapschema": "检查 LDAP 目录结构",
    "slaptest": "测试 LDAP 服务器连通性",
    "ldapadd": "向 LDAP 目录添加条目",
    "ldapcompare": "比较 LDAP 条目",
    "ldapdelete": "删除 LDAP 条目",
    "ldapmodify": "修改 LDAP 条目",
    "ldapsearch": "查询 LDAP 目录",
    "ldapwhoami": "显示当前 LDAP 绑定身份",
    "ocspcheck": "检查证书的 OCSP 吊销状态",
    "tsig-keygen": "生成 TSIG 密钥",
    "nsupdate": "DNS 动态更新",
    "sso_util": "单点登录辅助工具",

    # --- 邮件与打印 ---
    "postfix": "Postfix 邮件服务器",
    "postconf": "查看/修改 Postfix 配置",
    "postmap": "生成 Postfix 查找表",
    "postqueue": "查看/清空邮件队列",
    "postsuper": "Postfix 队列管理",
    "postcat": "按队列 ID 显示邮件内容",
    "postalias": "管理 Postfix 别名",
    "postdrop": "以 postdrop 用户提交邮件",
    "postkick": "踢出发送中的邮件",
    "postlock": "锁定 Postfix 队列",
    "postlog": "查看 mail.log",
    "postmulti": "Postfix 多队列管理",
    "mailq": "查看邮件队列",
    "mailx": "发送/读取邮件",
    "sendmail": "提交邮件给 MTA",
    "lpstat": "查看打印队列",
    "lpadmin": "管理 CUPS 打印机",
    "lpr": "提交打印作业",
    "lprm": "取消打印作业",
    "lpq": "查看打印队列",
    "lpc": "管理 CUPS 打印队列",
    "lpinfo": "列出可用打印机",
    "lpmove": "移动打印作业",
    "cupsctl": "CUPS 服务控制",
    "cupsfilter": "转换文件并送入打印队列",
    "cups-config": "查看 CUPS 编译选项",

    # --- Python / Perl 版本化别名 ---
    "2to3": "把 Python 2 代码转换成 Python 3",
    "2to3-3.8": "Python 3.8 自带的 2to3 转换器",
    "2to3-3.9": "Python 3.9 自带的 2to3 转换器",
    "idle3": "Python 官方 IDLE 编辑器",
    "idle3.8": "Python 3.8 的 IDLE 编辑器",
    "idle3.9": "Python 3.9 的 IDLE 编辑器",
    "easy_install": "setuptools 的旧版安装命令",
    "pydoc": "Python 文档浏览器",
    "pydoc3.8": "Python 3.8 的文档浏览器",
    "pydoc3.9": "Python 3.9 的文档浏览器",
    "pip3.8": "Python 3.8 的 pip",
    "pip3.9": "Python 3.9 的 pip",
    "python3.8": "Python 3.8 解释器",
    "python3.9": "Python 3.9 解释器",
    "python3.12": "Python 3.12 解释器",
    "perldoc": "查看 Perl 文档",
    "perlbug": "提交 Perl bug 报告",
    "perlivp": "检查 Perl 文件的语法问题",
    "perlthanks": "列出 Perl 贡献者",
    "prove": "Perl 测试运行器（Test::Harness）",
    "pod2man": "把 Perl POD 转成 man 手册",
    "pod2html": "把 Perl POD 转成 HTML",
    "pod2text": "把 Perl POD 转成纯文本",
    "pod2usage": "从 Perl POD 生成 usage 信息",
    "podchecker": "检查 Perl POD 格式",
    "podselect": "筛选 POD 段落",
    "podselect": "按关键词筛选 POD 段落",
    "config_data": "查询 Perl 模块的安装配置",
    "corelist": "列出 Perl 核心模块",
    "lwp-request": "Perl 的 HTTP 客户端",
    "lwp-download": "Perl 的命令行下载工具",
    "lwp-mirror": "Perl 的站点镜像工具",
    "lwp-dump": "转储 HTTP 流量",
    "macbinary": "编解码 MacBinary 二进制格式",
    "binhex": "编解码 BinHex 格式",
    "uuencode": "uuencode 编码",
    "debinhex": "解码 BinHex",
    "par.pl": "并行化文本处理的 Perl 脚本",
    "psm": "Postfix 的队列管理脚本",
    "ptar": "Perl 实现的 tar",
    "ptargrep": "在 tar 包内搜索",
    "ptardiff": "比较两个 tar 包",
    "scandeps": "扫描 Perl 脚本的依赖",
    "scal": "SCO 反汇编工具",

    # --- 其它开发工具 ---
    "rails": "Ruby on Rails 命令行",
    "rake": "Ruby 任务构建工具",
    "rdoc": "Ruby 文档生成器",
    "irb": "Ruby 交互式解释器",
    "captoinfo": "查看 OpenSSL capability 变量",
    "enc2xs": "为 Encrypt.pm 生成编码模块",
    "encguess": "猜测文件编码",
    "getopts": "解析命令行选项（Perl 脚本常用）",
    "hash": "校验和与校验工具",
    "hexdump": "以十六进制查看文件内容",
    "xxd": "十六进制查看与转换文件内容",
    "vtool": "查看 Mach-O 文件的工具链信息",
    "codesign_allocate": "为旧式代码签名预留空间",
    "tiffutil": "操作 TIFF 图像",
    "stapler": "处理 PDF 表单数据",
    "xartutil": "管理 Xcode 资源索引",
    "xgettext": "从源码提取国际化字符串",
    "xcstrings": "管理 Xcode 字符串目录",
    "ctf_insert": "插入 CoreTypes 标识符",
    "serialver": "查询 Mach-O 序列化版本号",
    "setregion": "设置系统区域设置",
    "languagesetup": "设置系统语言",
    "localemanager": "管理语言包",
    "hostinfo": "显示主机配置信息",
    "sfltool": "处理 Finder 的 .DS_Store 文件",
    "sdp": "服务发现协议命令行",
    "sharing": "管理文件共享",
    "shar": "老式共享命令",
    "tickety": "计时器工具",
    "xctrace": "Instruments 命令行",
    "dumpstate": "生成系统诊断报告",
    "powermetrics": "功耗与频率监控",

    # --- 本机工具补充 ---
    "lark-cli": "飞书（Lark）官方命令行工具",
    "trae": "Trae IDE 命令行入口",
    "trae-sandbox": "Trae 的沙箱执行器",
    "mcode-tools-cn": "MiniMax Code 工具集（国内版）",
    "mcode-tools-global": "MiniMax Code 工具集（国际版）",
    "mavis-trash": "MiniMax Code 的回收站清理命令",
    "prlctl": "Parallels 虚拟机控制命令",
    "prl_convert": "Parallels 磁盘镜像转换",
    "prl_disk_tool": "Parallels 磁盘管理",
    "prl_perf_ctl": "Parallels 性能调优",
    "prlcopy": "复制 Parallels 虚拟机",
    "prlexec": "在 Parallels 虚拟机中执行命令",
    "prlsrvctl": "Parallels 虚拟化服务控制",
    "prlcore2dmp": "把 Parallels 核心转成崩溃转储",
    "power_report.sh": "生成电池与电源状态报告",
    "repairHomePermissions": "修复用户主目录的权限",
    "resolveLinks": "解析 Finder 别名与符号链接",
    "resourceshrinker": "压缩/清理应用资源包",
    "omni_ntfs_fix": "修复 NTFS 卷的写入问题",
    "omni_ntfs-formatter": "格式化 NTFS 卷",
    "screencapture": "截屏",
    "sips": "转换图片尺寸与格式",
    "agent-browser": "供 AI 使用的浏览器自动化 CLI",
    "agent-desktop": "供 AI 使用的桌面自动化 CLI",
    "opencli": "把任意网站变成 AI 可调用的 CLI",
    "lark-cli": "飞书官方命令行工具",
    "nmedit": "管理 Numbers 表格",
    "apm": "Atom 包管理器",
    "atom": "Atom 编辑器",
    "agvtool": "生成版本号（Info.plist 注入）",
    "chat": "talk 聊天客户端",
    "mail": "读取或发送邮件",
    "rview": "在终端里浏览网页",
    "expect": "交互式程序自动化脚本",
    "pcap-config": "配置抓包接口",
    "pcsctest": "测试 SIM/USIM 卡片工具",
    "tclsh": "Tcl 脚本解释器",
    "tkcon": "Tcl/Tk 控制台",
    "wish": "带窗口的 Tcl/Tk 解释器",
    "gnumake": "GNU make",
    "gm4": "macOS 的 M4 宏处理器",
    "gperf": "生成完美哈希函数",
    "gpg": "GnuPG 加密签名工具",
    "openssl": "TLS/SSL 与通用加密工具箱",
    "uucp": "旧版 UUCP 传输工具",
    "uulog": "UUCP 传输日志",
    "uuname": "UUCP 节点名",
    "uustat": "UUCP 传输状态",
    "uuto": "UUCP 传输配置",
    "uuxqt": "UUCP 远程执行",
    "uuchk": "检查 UUCP 配置",
    "uucico": "UUCP 节点间传输",
    "uuconv": "UUCP 编码转换",
    "uucp": "UUCP 传输",
    "uupick": "从 uu 编码文件中提取内容",
    "uusched": "UUCP 传输调度",
    "diskutil": "管理磁盘与分区",
    "chflags": "修改文件标志位",
    "chsh": "修改用户登录 shell",
    "chfn": "修改用户全名与备注",
    "passwd": "修改密码与账户信息",
    "pwpolicy": "查看与设置密码策略",
    "systemsetup": "系统设置（管理员权限）",
    "nvram": "读写 NVRAM 变量",
    "atsutil": "管理 ATS 字体数据库",
    "spctl": "查询 Gatekeeper 评估",
    "tccutil": "管理隐私授权",
    "sfutil": "查看系统完整性信息",
    "sealedutil": "管理密封系统卷",
    "fdesetup": "配置 FileVault 磁盘加密",
    "fdeutil": "FileVault 状态工具",
    "diskutil": "磁盘工具命令行",
    "asr": "磁盘镜像复制/恢复",
    "bless": "设置启动选项",
    "bootcampd": "Boot Camp 迁移服务",
    "createUser": "创建用户账号",
    "createmainaccount": "创建主管理员账号",
}

KNOWN.update(KNOWN_EXTRA)

# 最后一轮补充
KNOWN.update({
    "apkanalyzer": "分析 Android APK 的资源与代码",
    "simctl": "管理 iOS 模拟器（装 App、截图、启动）",
    "avconvert": "在常用音视频格式之间转换",
    "afconvert": "音频格式转换",
    "asr": "Apple Software Restore：复制或恢复磁盘镜像",
    "ditto": "复制/打包文件并保留资源分支与扩展属性",
    "tccutil": "管理应用隐私与权限授权",
    "sqlite3": "命令行 SQLite 数据库客户端",
    "swiftlint": "Swift 代码风格检查工具",
    "swiftformat": "Swift 代码格式化工具",
    "xcodegen": "由 YAML 描述生成 Xcode 工程文件",
    "xcbeautify": "把 xcodebuild 输出渲染得更易读",
    "xcpretty": "把 xcodebuild 输出渲染得更易读",
    "xccov": "查看 Xcode 的代码覆盖率报告",
    "xcrun": "在 Xcode 工具链中查找并运行命令",
    "gdate": "GNU coreutils 的 date（更完整的日期处理）",
    "gsed": "GNU coreutils 的 sed",
    "ggrep": "GNU coreutils 的 grep",
    "gln": "GNU coreutils 的 ln",
    "gtar": "GNU coreutils 的 tar",
    "gcp": "GNU coreutils 的 cp",
    "gmv": "GNU coreutils 的 mv",
    "grm": "GNU coreutils 的 rm",
    "gmkdir": "GNU coreutils 的 mkdir",
    "cat": "拼接文件内容并输出",
    "httpd": "Apache HTTP 服务器",
    "htpasswd": "管理 Basic 认证的密码文件",
    "openssl": "TLS/SSL 与通用加密工具箱",
    "pax": "POSIX 归档工具",
    "vips": "libvips 的图像处理命令行",
    "aapt": "Android 资源打包工具",
    "aidl": "Android 接口定义语言编译器",
    "dx": "Android DEX 转换工具",
    "zipalign": "对齐 APK 内的未压缩文件以优化运行时",
    "apksigner": "给 APK 签名",
    "bundletool": "生成 Android App Bundle 的各种拆分",
    "lint": "Android 静态检查工具",
    "r8": "Android 代码压缩与混淆工具",
    "retrace": "还原混淆后的堆栈",
    "apkanalyzer2": "分析 Android APK",
})


# --------------------------------------------------------------------------
# 2. man 页 / brew 说明的缓存
# --------------------------------------------------------------------------

CACHE_TTL = 7 * 24 * 3600


def _now():
    import time
    return int(time.time())


def _load_cache():
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return (data.get("man", {}), data.get("brew", {}),
                    data.get("stamp", 0))
    except (OSError, ValueError):
        pass
    return {}, {}, 0


def _save_cache(man_cache, brew_cache):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        # a staging name of its own for every write, and never follow a
        # symlink planted at that path
        staging = "%s.%s.tmp" % (CACHE_FILE, uuid.uuid4().hex[:8])
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(staging, flags, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"man": man_cache, "brew": brew_cache, "stamp": _now()},
                          handle, ensure_ascii=False)
        except BaseException:
            try:
                os.unlink(staging)
            except OSError:
                pass
            raise
        os.replace(staging, CACHE_FILE)
    except OSError:
        pass


_MAN_RE = re.compile(r"^\.Sh NAME\s*$(.*?)(?=^\.Sh |\Z)", re.M | re.S)
_ND_RE = re.compile(r"^\.Nd\s+(.+)$", re.M)
_ROFF_CLEAN = [
    ("\\-", "-"), ("\\&", ""), ("\\fB", ""), ("\\fR", ""),
    ("\\fI", ""), ("\\fP", ""), ("\\(aq", "'"), ("\\(dq", '"'),
    ("\\(bu", "*"), ("\\(dq", ""),
]


def _clean_roff(text):
    for old, new in _ROFF_CLEAN:
        text = text.replace(old, new)
    return re.sub(r"\\[a-zA-Z]{2}", "", text).strip()


def man_description(name):
    """One-line description from the local macOS man page."""
    man_cache, _, _ = _load_cache()
    if name in man_cache:
        return man_cache[name]
    for section in ("1", "8", "5", "3", "6"):
        path = "/usr/share/man/man%s/%s.%s" % (section, name, section)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            continue
        match = _MAN_RE.search(text)
        if not match:
            continue
        parts = _ND_RE.findall(match.group(1))
        if not parts:
            continue
        description = _clean_roff(" ".join(p.strip() for p in parts))
        description = re.sub(r"\s+", " ", description).strip(" ,")
        if description:
            man_cache[name] = description
            _, brew_cache, _ = _load_cache()
            _save_cache(man_cache, brew_cache)
            return description
    return None


def _brew_desc(name):
    """Description of one Homebrew formula."""
    import subprocess
    try:
        proc = subprocess.run(["brew", "info", "--json=v2", name],
                              capture_output=True, text=True, timeout=60)
    except Exception:  # noqa: BLE001
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError:
        return None
    for formula in data.get("formulae", []):
        if formula.get("name") == name:
            return formula.get("desc")
    return None


def brew_descriptions(formulae):
    """Descriptions for Homebrew formulae, cached on disk for a week.

    A batched `brew info --json=v2 <names>` aborts entirely when one formula
    comes from an untrusted tap, so each formula is queried on its own.
    """
    import time
    from concurrent.futures import ThreadPoolExecutor

    formulae = list(formulae)
    if not formulae:
        return {}
    man_cache, brew_cache, stamp = _load_cache()
    fresh = (time.time() - stamp) < CACHE_TTL
    missing = [name for name in formulae
               if not (fresh and brew_cache.get(name))]
    if missing:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for name, desc in zip(missing, pool.map(_brew_desc, missing)):
                if desc:
                    brew_cache[name] = desc
        _save_cache(man_cache, brew_cache)
    return {name: brew_cache.get(name) for name in formulae}


# --------------------------------------------------------------------------
# 3. 兜底说明
# --------------------------------------------------------------------------

FALLBACKS = {
    "system": "macOS 系统自带命令，一般无需手动使用",
    "manual": "手动安装的命令，未收录说明",
    "backup": "旧版本备份文件，不是真正的可执行工具",
}


def fallback_description(manager, path):
    """An honest description when nothing better is available."""
    base = FALLBACKS.get(manager)
    if base:
        return base
    if path:
        suffix = os.path.splitext(path)[1]
        if suffix in (".py",):
            return "Python 脚本工具"
        if suffix in (".pl",):
            return "Perl 脚本工具"
        if suffix in (".rb",):
            return "Ruby 脚本工具"
        if suffix in (".sh",):
            return "Shell 脚本工具"
    return "命令行工具"


def describe(name, path=None, manager=None, metadata=None):
    """Best available description for one command."""
    if name in KNOWN:
        return KNOWN[name], "known"
    if metadata:
        text = metadata.get("description") or metadata.get("summary")
        if text and str(text).strip():
            return str(text).strip(), "metadata"
    text = man_description(name)
    if text:
        return text, "man"
    return fallback_description(manager, path), "fallback"
