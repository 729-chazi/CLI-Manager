#!/usr/bin/env python3
"""
CLI Manager — 本机所有 CLI 工具的管理面板。

用法：
    python3 cli_manager.py                # 启动并打开浏览器
    python3 cli_manager.py --port 9000    # 指定端口
    python3 cli_manager.py --no-browser   # 不自动打开浏览器
"""
import argparse
import os
import sys
import threading
import time
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import server


def main():
    parser = argparse.ArgumentParser(description="管理本机所有 CLI 工具")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8756)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--allow-remote", action="store_true",
                        help="允许监听非本机地址（危险：API 可驱动包管理器）")
    args = parser.parse_args()

    if args.host not in ("127.0.0.1", "localhost", "::1") and not args.allow_remote:
        parser.error("监听 %s 需要显式加 --allow-remote" % args.host)

    print("正在扫描本机 CLI…")
    inv = server.STATE.rescan()
    summary = server.STATE.summary()
    print("共发现 %d 个包 / %d 个命令（另有 %d 个含遮挡副本的包）"
          % (summary["total"], summary["commands"], summary["shadowed"]))

    httpd = server.serve(args.host, args.port)
    bound = httpd.server_address[1]
    url = "http://%s:%d/" % (args.host, bound)
    # machine-readable line the native client waits for
    print("CLI_MANAGER_PORT=%d" % bound, flush=True)
    print("CLI Manager 已启动: %s" % url)
    print("按 Ctrl+C 退出")

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在退出…")
        httpd.shutdown()


if __name__ == "__main__":
    main()
