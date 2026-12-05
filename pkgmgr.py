#!/usr/bin/env python3
"""
pkgmgr — 各包管理器的版本查询与升级执行。

版本来源：
  brew  → brew outdated --json=v2 + brew info --json=v2
  npm   → registry.npmjs.org/<pkg>/latest
  pip   → pypi.org/pypi/<pkg>/json
  GitHub→ api.github.com/repos/<repo>/releases/latest

网络：所有请求都走 netproxy 的直连代理，绕开被劫持的 fake-IP DNS。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request

# 手工安装但有官方 GitHub Release 的工具
GITHUB_RELEASES = {
    "asc": {
        "repo": "rorkai/App-Store-Connect-CLI",
        "asset": "asc_{version}_macOS_{arch}",
        "arch": {"x86_64": "amd64", "arm64": "arm64"},
    },
}

NPM_REGISTRY = "https://registry.npmjs.org"
PYPI_API = "https://pypi.org/pypi"
GITHUB_API = "https://api.github.com"


def _parse_version(text):
    """Split a version into comparable core segments and a prerelease tail."""
    value = (text or "").strip()
    if value[:1] in ("v", "V"):
        value = value[1:]
    if "+" in value:
        value = value.split("+", 1)[0]
    core, _, prerelease = value.partition("-")
    segments = []
    for raw in core.split("."):
        digits = ""
        for char in raw:
            if char.isdigit():
                digits += char
            else:
                break
        segments.append((int(digits) if digits else 0, raw))
    tail = prerelease.split(".") if prerelease else []
    return segments, tail


def compare_versions(left, right):
    """Semver-ish comparison, kept identical to the Swift and JS clients.

    * a leading "v" is ignored, "+build" metadata is ignored
    * missing numeric segments count as zero, so 1.0 == 1.0.0
    * a release outranks its own prerelease (1.2.0 > 1.2.0-stable)
    * prerelease identifiers follow semver (numeric < alphanumeric)
    * non-numeric segments fall back to text, so brew's r3223 > r3222
    """
    left_core, left_pre = _parse_version(left)
    right_core, right_pre = _parse_version(right)
    for index in range(max(len(left_core), len(right_core))):
        x = left_core[index] if index < len(left_core) else (0, "0")
        y = right_core[index] if index < len(right_core) else (0, "0")
        if x[0] != y[0]:
            return 1 if x[0] > y[0] else -1
        if x[1] != y[1]:
            return 1 if x[1] > y[1] else -1
    if bool(left_pre) != bool(right_pre):
        return 1 if not left_pre else -1
    for index in range(max(len(left_pre), len(right_pre))):
        if index >= len(left_pre):
            return -1
        if index >= len(right_pre):
            return 1
        x, y = left_pre[index], right_pre[index]
        x_numeric, y_numeric = x.isdigit(), y.isdigit()
        if x_numeric and y_numeric:
            if int(x) != int(y):
                return 1 if int(x) > int(y) else -1
        elif x_numeric:
            # SemVer 2.0.0 §11.4.3: numeric identifiers always have lower precedence
            return -1
        elif y_numeric:
            return 1
        elif x != y:
            return 1 if x > y else -1
    return 0


def is_newer(candidate, current):
    return compare_versions(candidate, current) > 0


def _http_json(url, proxy_url=None, timeout=25):
    handlers = []
    if proxy_url:
        handlers.append(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    else:
        handlers.append(urllib.request.ProxyHandler({}))
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(url, headers={
        "User-Agent": "cli-manager/1.0",
        "Accept": "application/json",
    })
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _run(cmd, timeout=300, env=None, cwd=None):
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout,
        stdin=subprocess.DEVNULL, env=env, cwd=cwd,
    )


def latest_npm(package, proxy_url=None):
    data = _http_json("%s/%s/latest" % (NPM_REGISTRY, urllib.parse.quote(package, safe="@/")), proxy_url)
    return data.get("version")


def latest_pypi(package, proxy_url=None):
    data = _http_json("%s/%s/json" % (PYPI_API, urllib.parse.quote(package)), proxy_url)
    return (data.get("info") or {}).get("version")


def latest_uv(package, proxy_url=None):
    """uv tools are usually published on PyPI, so the PyPI index is the best
    available answer for their latest version."""
    return latest_pypi(package, proxy_url)


def latest_crates_io(package, proxy_url=None):
    """The newest published version of a Rust crate."""
    data = _http_json("https://crates.io/api/v1/crates/%s"
                      % urllib.parse.quote(package), proxy_url)
    crate = data.get("crate") or {}
    return crate.get("max_stable_version") or crate.get("max_version")


def latest_go_module(module, proxy_url=None, env=None):
    """The newest published version of a Go module."""
    proc = _run(["go", "list", "-m", "-versions", module], timeout=180, env=env)
    if proc.returncode != 0:
        return None
    text = proc.stdout.strip()
    if not text:
        return None
    versions = text.split()
    # "<module> v1.2.3 v1.2.4 …"
    return versions[-1].lstrip("v") if len(versions) > 1 else None


def latest_gem(package, proxy_url=None, env=None):
    """The newest published version of a Ruby gem."""
    proc = _run(["gem", "list", "--remote", "--all", package], timeout=240, env=env)
    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        if line.startswith(package + " ("):
            inner = line[line.find("(") + 1:line.rfind(")")]
            parts = [p.strip() for p in inner.split(",") if p.strip()]
            return parts[0] if parts else None
    return None


def latest_github(repo, proxy_url=None):
    data = _http_json("%s/repos/%s/releases/latest" % (GITHUB_API, repo), proxy_url)
    tag = data.get("tag_name") or ""
    return tag[1:] if tag.startswith("v") else tag


def brew_outdated(proxy_url=None, env=None):
    """Outdated formulae with their installed and latest versions."""
    proc = _run(["brew", "outdated", "--json=v2"], timeout=180, env=env)
    if proc.returncode != 0:
        return []
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError:
        return []
    formulae = data.get("formulae", []) or []
    names = [f.get("name") for f in formulae if f.get("name")]
    latest = {}
    if names:
        info = _run(["brew", "info", "--json=v2"] + names, timeout=240, env=env)
        if info.returncode == 0:
            try:
                for entry in json.loads(info.stdout).get("formulae", []):
                    versions = entry.get("versions") or {}
                    latest[entry.get("name")] = versions.get("stable")
            except ValueError:
                pass
    out = []
    for entry in formulae:
        name = entry.get("name")
        installed = (entry.get("installed_versions") or [None])[0]
        out.append({
            "name": name,
            "installed": installed,
            "latest": latest.get(name),
            "manager": "brew",
        })
    return out


# Package names come from the inventory, but they still reach a command
# line, so they are restricted to characters no package manager would use and
# may never be mistaken for an option.
#
# Two shapes must be accepted:
#   * an npm scoped package   @scope/name
#   * a plain name             openssl@3, charset-normalizer, anyio
# A leading "-" is still rejected, so the name can never become an option.
SAFE_NAME = re.compile(
    r"^(@[A-Za-z0-9._-]+/[A-Za-z0-9._-]+|[A-Za-z0-9][A-Za-z0-9._@+-]*)$"
)


# Go module paths look like "github.com/user/repo" — not npm names, but
# they must not be able to smuggle an option into the command line either.
SAFE_MODULE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._~/-]*[A-Za-z0-9]$")


def safe_module(path):
    if not path or not SAFE_MODULE.match(path) or ".." in path:
        raise RuntimeError("模块路径不合法: %r" % (path,))
    return path


def safe_package(name):
    if not name or not SAFE_NAME.match(name):
        raise RuntimeError("包名不合法: %r" % (name,))
    return name


def update_plan(manager, package, name=None, scope=None, prefix=None,
                  pip=None, python=None):
    """The argv used to upgrade one package.

    `scope` is "user" or "system" for pip: the inventoried user-site packages
    live under ~/Library/Python, which comes first on sys.path, so they must be
    upgraded with --user. A system-site package upgraded with --user would
    install a second copy under the home directory while the old system copy
    keeps winning — the upgrade would silently do nothing.
    """
    if manager == "manual" or not package:
        return None
    if manager == "go":
        # a module path is not an npm-style name and has its own check
        return ["go", "install", "%s@latest" % safe_module(package)]
    package = safe_package(package)
    if manager == "brew":
        return ["brew", "upgrade", package]
    if manager == "npm":
        argv = ["npm", "install", "-g", "%s@latest" % package]
        # a package installed with a custom prefix has to be upgraded in
        # place, otherwise npm puts a second copy into the global prefix
        if prefix:
            argv += ["--prefix", prefix]
        return argv
    if manager == "cargo":
        return ["cargo", "install", "--force", package]
    if manager == "gem":
        return ["gem", "update", package]
    if manager == "pip":
        if pip:
            # a venv has its own pip — the system one would install a second
            # copy into the user site instead of updating the venv
            return [pip, "install", "-U", package]
        if python:
            # the venv was created without pip (uv does that) — uv can still
            # update it, and it knows the venv is there
            return ["uv", "pip", "install", "--python", python, "-U", package]
        argv = ["pip3", "install", "-U"]
        if scope != "system":
            argv.append("--user")
        return argv + [package]
    if manager == "uv":
        return ["uv", "tool", "upgrade", package]
    return None


def update_github_tool(name, job=None, proxy_url=None):
    """Install a GitHub-release tool (e.g. asc) with checksum verification."""
    spec = GITHUB_RELEASES.get(name)
    if not spec:
        raise RuntimeError("没有 %s 的更新通道" % name)
    version = latest_github(spec["repo"], proxy_url)
    if not version:
        raise RuntimeError("无法获取 %s 的最新版本" % name)

    machine = os.uname().machine
    arch = spec["arch"].get(machine)
    if not arch:
        raise RuntimeError("没有适配 %s 的官方构建" % machine)
    asset = spec["asset"].format(version=version, arch=arch)
    base = "https://github.com/%s/releases/download/%s" % (spec["repo"], version)

    if job:
        job.write("下载 %s" % asset)
    # fetch into memory: the checksum must cover the exact bytes we install,
    # otherwise a file swapped between verify and copy slips through
    payload = _download_bytes("%s/%s" % (base, asset), proxy_url)
    try:
        checksum_text = _download_bytes(
            "%s/%s_%s_checksums.txt" % (base, name, version), proxy_url)
    except Exception as exc:
        raise RuntimeError("无法下载官方校验和文件，拒绝安装: %s" % exc)

    expected = None
    for line in checksum_text.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == asset:
            expected = parts[0]
    actual = _sha256_bytes(payload)
    if not expected:
        raise RuntimeError("校验和文件中没有 %s 的条目，拒绝安装" % asset)
    if expected != actual:
        raise RuntimeError("校验和不匹配，放弃安装")
    if job:
        job.write("校验和验证通过")

    dest_dir = os.path.expanduser("~/.local/bin")
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, name)
    if os.path.exists(dest):
        backup = "%s.%s.bak" % (dest, _installed_version(dest) or "old")
        shutil.copy2(dest, backup)
        if job:
            job.write("已备份旧版本 → %s" % backup)
    # write beside the target, then rename: no window where a partial file
    # sits at the final path. O_EXCL|O_NOFOLLOW so a pre-planted symlink
    # cannot redirect the write.
    staging = os.path.join(dest_dir, ".%s.%d.tmp" % (name, os.getpid()))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(staging, flags, 0o755)
    with os.fdopen(fd, "wb") as handle:
        handle.write(payload)
    os.replace(staging, dest)
    if job:
        job.write("已安装 %s %s → %s" % (name, version, dest))
    return {"name": name, "version": version, "path": dest}


def _installed_version(path):
    proc = _run([path, "--version"], timeout=15)
    text = (proc.stdout or proc.stderr or "").strip()
    match = re.search(r"(\d+\.\d+(?:\.\d+)?)", text)
    return match.group(1) if match else None


def _sha256(path):
    import hashlib
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_bytes(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


def _download_bytes(url, proxy_url=None):
    handlers = [urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}
                                            if proxy_url else {})]
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(url, headers={"User-Agent": "cli-manager/1.0"})
    with opener.open(request, timeout=300) as response:
        return response.read()


def _download(url, dest, proxy_url=None):
    with open(dest, "wb") as handle:
        handle.write(_download_bytes(url, proxy_url))
    return dest


def run_update(manager, package, name=None, job=None, env=None, proxy_url=None,
                scope=None, prefix=None, pip=None, python=None):
    """Upgrade one package, streaming output into the job log."""
    if manager == "manual":
        if name in GITHUB_RELEASES:
            return update_github_tool(name, job=job, proxy_url=proxy_url)
        raise RuntimeError("%s 没有可用的升级通道（它不由包管理器安装）" % (name or "该命令"))
    argv = update_plan(manager, package, scope=scope, prefix=prefix,
                            pip=pip, python=python)
    if not argv:
        raise RuntimeError("该工具没有可用的升级通道")
    if job:
        job.write("$ %s" % " ".join(argv))
    try:
        proc = subprocess.Popen(
            argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, env=env, text=True, bufsize=1,
            start_new_session=True,
        )
    except FileNotFoundError:
        raise RuntimeError("找不到命令 '%s'（请确认已安装且在 PATH 中）" % argv[0])

    import signal
    import threading
    timed_out = threading.Event()

    def _kill_on_timeout():
        timed_out.set()
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError):
            try:
                proc.kill()
            except OSError:
                pass

    watchdog = threading.Timer(600.0, _kill_on_timeout)
    watchdog.daemon = True
    watchdog.start()
    try:
        for line in proc.stdout:
            if job:
                job.write(line.rstrip())
        proc.wait()
    finally:
        watchdog.cancel()

    if timed_out.is_set():
        raise RuntimeError("%s 执行超时（超过 10 分钟），已中止" % argv[0])
    if proc.returncode != 0:
        raise RuntimeError("%s 退出码 %d" % (argv[0], proc.returncode))
    return {"command": " ".join(argv), "returncode": 0}


def uninstall_plan(manager, package, name=None, scope=None, prefix=None,
                     pip=None, python=None):
    if manager == "manual":
        raise RuntimeError("%s 没有可用的卸载通道（它不由包管理器安装）" % (name or "该命令"))
    if not package:
        return None
    if manager == "go":
        # go has no clean uninstall — the binary has to be removed by hand
        safe_module(package)
        return None
    package = safe_package(package)
    if manager == "brew":
        return ["brew", "uninstall", package]
    if manager == "npm":
        argv = ["npm", "uninstall", "-g", package]
        if prefix:
            argv += ["--prefix", prefix]
        return argv
    if manager == "pip":
        if pip:
            return [pip, "uninstall", "-y", package]
        if python:
            return ["uv", "pip", "uninstall", "--python", python, package]
        # pip uninstall does not accept --user; it removes from whichever site owns the package
        return ["pip3", "uninstall", "-y", package]
    if manager == "uv":
        return ["uv", "tool", "uninstall", package]
    if manager == "cargo":
        return ["cargo", "uninstall", package]
    if manager == "gem":
        return ["gem", "uninstall", package, "-a", "-x"]
    return None
