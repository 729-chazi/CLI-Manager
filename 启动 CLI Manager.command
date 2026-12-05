#!/bin/bash
# 双击启动 CLI Manager
cd "$(dirname "$0")" || exit 1
exec /usr/bin/python3 cli_manager.py
