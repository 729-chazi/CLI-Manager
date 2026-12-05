#!/usr/bin/env python3
"""
scanner — 盘点本机所有 CLI 工具。

对每个 PATH 中的可执行文件，判断它由谁安装（Homebrew / npm 全局 / pip /
uv / 手工 / 系统自带），并直接读取对应包管理器的元数据拿到版本号。

刻意不逐个执行 `--version`：
  · 231 个命令串行跑要几十秒
  · 有些命令（如 fastapi、playwright）会拉起浏览器或起服务，有副作用
版本优先从包管理器元数据读；读不到的留空，由详情面板按需单独探测。
"""
import glob
import json
import os
import re
import signal
import subprocess
import threading
import time

import descriptions

SYSTEM_DIRS = {
    "/usr/bin", "/bin", "/usr/sbin", "/sbin",
    "/System/Cryptexes/App/usr/bin",
    "/Library/Apple/usr/bin",
    "/usr/local/sbin",
}

EXTRA_DIRS = [
    "~/.cargo/bin",
    "~/go/bin",
    "~/.gem/ruby/*/bin",
    "~/.local/bin",
    "~/.local/share/pnpm",
    "~/.npm-global/bin",
    "~/.npm/bin",
    "~/.bun/bin",
    "~/.yarn/bin",
    "~/.deno/bin",
    "~/.volta/bin",
    "~/.go/bin",
    "~/bin",
    "~/.local/share/uv/tools",
    "~/.config/yarn/global/node_modules/.bin",
    "~/Library/Python",
    "~/Library/Android/sdk/platform-tools",
    "~/Library/Android/sdk/cmdline-tools/latest/bin",
    "~/Library/Android/sdk/emulator",
    "~/Library/Java/JavaVirtualMachines",
    "~/.minimax/bin",
    "~/.kimi-code/bin",
    "~/.lark-cli/bin",
    "~/.pi/agent/bin",
    "/opt/homebrew/bin",
    "/opt/homebrew/sbin",
    "/usr/local/bin",
    "/usr/local/sbin",
    "/opt/local/bin",
    "/usr/local/lib/python3.12/site-packages/bin",
]

GROUP_LABELS = [
    ("/Cellar/", "Homebrew"),
    ("/.npm-global/", "npm 全局"),
    ("/.npm/", "npm 全局"),
    ("/Library/Python/", "pip (用户)"),
    ("/site-packages/", "pip (用户)"),
    ("/.local/share/uv/tools/", "uv 工具"),
    ("/.local/bin/", "本地安装"),
    ("/.cargo/bin/", "Rust (cargo)"),
    ("/.bun/bin/", "Bun"),
    ("/Library/Android/sdk/", "Android SDK"),
    ("/JavaVirtualMachines/", "JDK"),
    ("/.minimax/", "MiniMax Code"),
    ("/.kimi-code/", "Kimi Code"),
    ("/.pi/agent/", "Pi Agent"),
    ("/opt/homebrew/", "Homebrew"),
    ("/usr/local/Cellar/", "Homebrew"),
]

# The bare word "version" is deliberately absent: "npm version" and
# "yarn version" rewrite package.json — probing must never mutate anything.
# "-v" is absent as well: "ls -v" sorts a directory listing and "env -v"
# prints the whole environment, neither of which is a version.
VERSION_ARG_FLAGS = ["--version", "-V"]

# A version has to stand on its own. "1.2" inside "pkg1.2" or inside a path
# like "/Python/3.9/bin" is part of something else, not a version number.
VERSION_TOKEN = re.compile(
    r"(?<![\w./-])v?\d+\.\d+(?:\.\d+)?(?:[-+][0-9A-Za-z.]+)?(?![\w.])")


_LOGIN_PATH_LOCK = threading.Lock()
_LOGIN_PATH_CACHE = None
_LOGIN_PATH_TS = 0.0


def _run(cmd, timeout=10, env=None):
    """Run a command, killing the whole process group on timeout."""
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, text=True, start_new_session=True,
            env=env,
        )
    except Exception:  # noqa: BLE001
        return 1, "", ""
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError):
            try:
                proc.kill()
            except OSError:
                pass
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        return 124, "", ""
    return proc.returncode, out or "", err or ""


def _login_path(force=False):
    """PATH entries only visible in an interactive login shell."""
    global _LOGIN_PATH_CACHE, _LOGIN_PATH_TS
    with _LOGIN_PATH_LOCK:
        now = time.monotonic()
        if not force and _LOGIN_PATH_CACHE is not None and (now - _LOGIN_PATH_TS) < 60.0:
            return list(_LOGIN_PATH_CACHE)
        code, out, _ = _run(["/bin/zsh", "-lic", "printf %s \"$PATH\""], timeout=12)
        result = []
        if code == 0:
            for line in reversed(out.strip().splitlines()):
                line = line.strip()
                if line.startswith("/") and ":" in line:
                    result = [p for p in line.split(":") if p]
                    break
        if code == 0 and result:
            _LOGIN_PATH_CACHE = result
            _LOGIN_PATH_TS = time.monotonic()
        return list(result)


def login_path():
    """The PATH of an interactive login shell (public for the server)."""
    return _login_path()


def enriched_path():
    """Build a complete PATH string combining login shell PATH, process PATH,
    and common macOS package-manager bin directories.

    A macOS .app launched by launchd inherits only /usr/bin:/bin:/usr/sbin:/sbin,
    which causes npm, brew, uv, cargo, go, pip3, etc. to fail with ENOENT.
    """
    ordered = []
    seen = set()
    fallbacks = [
        "/opt/homebrew/bin",
        "/opt/homebrew/sbin",
        "/usr/local/bin",
        "/usr/local/sbin",
        os.path.expanduser("~/.local/bin"),
        os.path.expanduser("~/.npm-global/bin"),
        os.path.expanduser("~/.cargo/bin"),
        os.path.expanduser("~/go/bin"),
        os.path.expanduser("~/.bun/bin"),
        os.path.expanduser("~/.volta/bin"),
    ]
    for raw in _login_path() + os.environ.get("PATH", "").split(":") + fallbacks:
        entry = os.path.expanduser(raw).strip()
        if not entry or entry in seen:
            continue
        seen.add(entry)
        ordered.append(entry)
    return ":".join(ordered)


def enriched_env(base_env=None):
    """Return a copy of the environment with PATH enriched from login shell."""
    env = dict(os.environ if base_env is None else base_env)
    env["PATH"] = enriched_path()
    return env


def effective_path(venv_dirs=None):
    """Ordered directories to scan, as (path, on_path) pairs.

    The *login shell* PATH is what the user's terminal actually gets, so it
    comes first — a GUI-launched app inherits a minimal PATH from launchd,
    and trusting that would report tools the user cannot run.

    EXTRA_DIRS are well-known install locations that are usually NOT on the
    PATH (for example ~/Library/Python/3.9/bin). They are scanned for
    completeness but flagged on_path=False, so they never claim to be the
    effective command.
    """
    ordered = []
    seen = set()

    def add(raw, on_path):
        path = os.path.expanduser(raw)
        if not path or path in seen:
            return
        seen.add(path)
        ordered.append((path, on_path))

    for raw in _login_path():
        add(raw, True)
    for raw in os.environ.get("PATH", "").split(":"):
        add(raw, True)

    for raw in EXTRA_DIRS:
        path = os.path.expanduser(raw)
        # ~/Library/Python and JavaVirtualMachines are parents, not bin dirs
        if raw in ("~/Library/Python", "~/Library/Java/JavaVirtualMachines"):
            for sub in sorted(glob.glob(path + "/*/bin")):
                add(sub, False)
            continue
        if any(ch in raw for ch in "*?["):
            for match in sorted(glob.glob(path)):
                add(match, False)
            continue
        add(path, False)

    # the scripts of a virtual environment are not on the PATH either, but
    # they are tools the user installed and may want to update
    for venv_bin in (venv_dirs or []):
        add(venv_bin, False)

    return ordered


def group_label(directory):
    for marker, label in GROUP_LABELS:
        if marker in directory:
            return label
    if directory in SYSTEM_DIRS or directory.startswith("/System/") \
            or directory.startswith("/Library/Apple/") \
            or directory.startswith("/var/run/com.apple.security.cryptexd/"):
        return "macOS 系统"
    if directory.startswith("/usr/local"):
        return "手工安装"
    return "其他"


def _is_executable(path):
    """Is this something the user could run?

    Symlinks count even when the target is gone — a broken link is exactly
    the kind of thing worth reporting.
    """
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if os.path.islink(path):
        return True
    if not (st.st_mode & 0o111):
        return False
    return st.st_size > 0


class Inventory:
    """Everything known about one installed CLI."""

    def __init__(self):
        self.clis = []
        self.packages = {}     # manager -> {pkg_name: {version, ...}}
        self.dirs = []
        self.dir_details = []
        self.generated_at = time.time()

    def to_dict(self):
        return {
            "generated_at": self.generated_at,
            "clis": self.clis,
            "packages": self.packages,
            "dirs": self.dirs,
            "dir_details": self.dir_details,
        }


def _brew_prefix():
    for prefix in ("/usr/local", "/opt/homebrew"):
        if os.path.isdir(os.path.join(prefix, "Cellar")):
            return prefix
    code, out, _ = _run(["brew", "--prefix"], timeout=15, env=enriched_env())
    if code == 0:
        candidate = out.strip()
        if candidate and os.path.isdir(os.path.join(candidate, "Cellar")):
            return candidate
    return None


def _version_sort_key(text):
    """Sort key that understands version numbers.

    Plain string sorting puts "3.9.0" after "3.10.0", so the newest
    installed build would not be picked.
    """
    key = []
    for part in re.split(r"[._-]", str(text)):
        digits = re.match(r"^(\d+)", part)
        if digits:
            key.append((1, int(digits.group(1)), ""))
        else:
            key.append((0, 0, part))
    return key


def scan_brew():
    """Installed formulae, read straight off the Cellar (no subprocess)."""
    prefix = _brew_prefix()
    if not prefix:
        return None, {}
    cellar = os.path.join(prefix, "Cellar")
    packages = {}
    try:
        formulae = sorted(os.listdir(cellar))
    except OSError:
        return prefix, packages
    for formula in formulae:
        fdir = os.path.join(cellar, formula)
        if not os.path.isdir(fdir):
            continue
        versions = sorted((d for d in os.listdir(fdir)
                           if os.path.isdir(os.path.join(fdir, d))),
                          key=_version_sort_key)
        if not versions:
            continue
        latest = versions[-1]
        packages[formula] = {
            "manager": "brew",
            "version": latest,
            "versions": versions,
            "path": os.path.join(fdir, latest),
            "source": prefix,
        }
    return prefix, packages


def scan_npm():
    """Global npm packages and the command names they own."""
    code, out, _ = _run(["npm", "config", "get", "prefix"], timeout=15, env=enriched_env())
    prefix = out.strip() if code == 0 else ""
    root = os.path.join(prefix, "lib", "node_modules") if prefix else ""
    if not root or not os.path.isdir(root):
        root = os.path.expanduser("~/.npm-global/lib/node_modules")
    if not os.path.isdir(root):
        return None, {}
    packages = {}
    try:
        root_entries = sorted(os.listdir(root))
    except OSError:
        return root, packages
    for entry in root_entries:
        if entry.startswith("."):
            continue
        pdir = os.path.join(root, entry)
        if not os.path.isdir(pdir):
            continue
        if entry.startswith("@"):
            for sub in sorted(os.listdir(pdir)):
                subdir = os.path.join(pdir, sub)
                if os.path.isdir(subdir):
                    _read_npm_pkg(subdir, packages)
        else:
            _read_npm_pkg(pdir, packages)
    npm_prefix = _prefix_of_modules(root) if root else ""
    for meta in packages.values():
        meta["prefix"] = npm_prefix
    return root, packages


def _read_npm_pkg(pdir, packages):
    manifest = os.path.join(pdir, "package.json")
    try:
        with open(manifest, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return
    name = data.get("name")
    if not name:
        return
    bins = {}
    bin_field = data.get("bin")
    if isinstance(bin_field, str):
        bins[name.split("/")[-1]] = bin_field
    elif isinstance(bin_field, dict):
        bins.update(bin_field)
    packages[name] = {
        "manager": "npm",
        "version": data.get("version"),
        "path": pdir,
        "bins": bins,
        "description": (data.get("description") or "")[:200],
    }


def _discover_venvs():
    """Python virtual environments under the home directory.

    A venv's scripts are not on the PATH, so without this they would never
    show up at all — and their packages could not be updated.
    """
    home = os.path.expanduser("~")
    skip = {"Library", "Applications", "node_modules", ".git", ".cache",
            ".npm", ".cargo", ".rustup", "go", "Movies", "Music", "Pictures",
            "Desktop", "Documents", "Downloads", ".Trash"}
    roots = []
    for current, dirs, files in os.walk(home):
        depth = current[len(home):].count(os.sep)
        if depth >= 3:
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d not in skip]
        if "pyvenv.cfg" in files:
            roots.append(current)
            dirs[:] = []          # a venv never contains another venv
    return sorted(roots)


def _pip_for_bin_dir(bin_dir):
    """The pip that belongs to a bin directory (a venv has its own)."""
    for name in ("pip3", "pip"):
        candidate = os.path.join(bin_dir, name)
        if os.path.exists(candidate):
            return candidate
    return None


def _site_packages_dirs():
    candidates = []
    patterns = [
        "~/Library/Python/*/lib/python/site-packages",
        "~/Library/Python/*/*/site-packages",
        "/Library/Python/*/lib/python/site-packages",
        "/Library/Frameworks/Python.framework/Versions/*/lib/python*/site-packages",
        "/usr/local/lib/python*/site-packages",
        "/usr/local/lib/python*/dist-packages",
        "~/opt/anaconda3/lib/python*/site-packages",
        "~/.local/lib/python*/site-packages",
        "~/.local/pipx/venvs/*/lib/python*/site-packages",
    ]
    for pattern in patterns:
        candidates.extend(glob.glob(os.path.expanduser(pattern)))
    return [c for c in candidates if os.path.isdir(c)]


def _bin_dir_for(site_dir):
    """The console-script directory belonging to a site-packages dir."""
    # <prefix>/lib/python3.9/site-packages  ->  <prefix>/bin
    prefix = os.path.dirname(os.path.dirname(os.path.dirname(site_dir)))
    return os.path.join(prefix, "bin")


def scan_pip(venvs=None):
    """Python distributions and the console scripts they install."""
    packages = {}
    site_dirs = [(d, None) for d in _site_packages_dirs()]
    for venv in (venvs if venvs is not None else _discover_venvs()):
        for path in glob.glob(os.path.join(venv, "lib", "python*", "site-packages")):
            site_dirs.append((path, venv))
    for site_dir, venv in site_dirs:
        bin_dir = _bin_dir_for(site_dir)
        for dist_info in glob.glob(os.path.join(site_dir, "*.dist-info")):
            name, version = _read_dist_metadata(dist_info)
            if not name:
                continue
            bins = _read_entry_points(dist_info)
            packages[name] = {
                "manager": "pip",
                "version": version,
                "path": dist_info,
                "bins": bins,
                "bin_dir": bin_dir,
                # a venv has its own pip — upgrading with the system one would
                # install a second copy into the user site
                "pip": _pip_for_bin_dir(bin_dir),
                "python": os.path.join(bin_dir, "python") if venv else None,
                "venv": venv,
                "description": _read_summary(dist_info),
            }
    return packages


def _read_summary(dist_info):
    """The one-line Summary from a distribution's METADATA."""
    meta = os.path.join(dist_info, "METADATA")
    try:
        with open(meta, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if line.startswith("Summary:"):
                    return line.split(":", 1)[1].strip()
                if not line.strip():
                    break
    except OSError:
        pass
    return None


def _read_dist_metadata(dist_info):
    meta = os.path.join(dist_info, "METADATA")
    name = version = None
    try:
        with open(meta, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if line.startswith("Name:") and name is None:
                    name = line.split(":", 1)[1].strip()
                elif line.startswith("Version:") and version is None:
                    version = line.split(":", 1)[1].strip()
                elif not line.strip():
                    break
    except OSError:
        pass
    if not name:
        base = os.path.basename(dist_info)
        stem = base[: -len(".dist-info")]
        if "-" in stem:
            name, _, version = stem.rpartition("-")
    return name, version


def _read_entry_points(dist_info):
    path = os.path.join(dist_info, "entry_points.txt")
    bins = {}
    in_section = False
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if line.startswith("["):
                    in_section = line.lower().startswith("[console_scripts")
                    continue
                if in_section and "=" in line:
                    key = line.split("=", 1)[0].strip()
                    if key:
                        bins[key] = line.split("=", 1)[1].strip()
    except OSError:
        pass
    return bins


def scan_uv():
    """uv-managed tools."""
    packages = {}
    pattern = os.path.expanduser("~/.local/share/uv/tools/*")
    for tool_dir in sorted(glob.glob(pattern)):
        if not os.path.isdir(tool_dir):
            continue
        name = os.path.basename(tool_dir)
        version = None
        for meta in glob.glob(os.path.join(tool_dir, "lib", "python*", "site-packages", "*.dist-info", "METADATA")):
            pkg_name, pkg_version = _read_dist_metadata(os.path.dirname(meta))
            if pkg_name:
                name, version = pkg_name, pkg_version
                break
        packages[name] = {
            "manager": "uv",
            "version": version,
            "path": tool_dir,
            "bins": {},
            # the tool directory may be named differently from the
            # distribution it installs — classify() must agree with the key
            "tool_dir": tool_dir,
        }
    return packages


def _npm_manifest(pdir):
    """name, version and the commands an npm package installs."""
    manifest = os.path.join(pdir, "package.json")
    try:
        with open(manifest, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None, None, {}
    name = data.get("name")
    version = data.get("version")
    bins = {}
    bin_field = data.get("bin")
    if isinstance(bin_field, str):
        if name:
            bins[name.split("/")[-1]] = bin_field
    elif isinstance(bin_field, dict):
        bins.update(bin_field)
    return name, version, bins


def _prefix_of_modules(pkg_dir):
    """The npm prefix a package directory belongs to."""
    parts = pkg_dir.split(os.sep)
    if "node_modules" not in parts:
        return ""
    idx = len(parts) - 1 - parts[::-1].index("node_modules")
    prefix = os.sep.join(parts[:idx])
    if prefix.endswith(os.sep + "lib"):
        prefix = prefix[:-len(os.sep + "lib")]
    return prefix


def _npm_package_for_binary(name, real_path, path_dir):
    """Find the npm package that provides a binary, whatever prefix it lives in.

    A tool installed with a custom prefix (npm i -g @larksuite/cli --prefix
    ~/.lark-cli) is invisible to the npm-root check, so it used to be
    reported as a hand-written script and never checked for updates.
    """
    # the real file may sit inside a node_modules tree — but only the
    # global layout (<prefix>/lib/node_modules) counts: a project's own
    # node_modules holds local dependencies, which must never be "upgraded"
    current = os.path.dirname(os.path.abspath(real_path))
    global_layout = os.sep + "lib" + os.sep + "node_modules" + os.sep
    for _ in range(8):
        parent = os.path.dirname(current)
        if global_layout in current + os.sep and (
                os.path.basename(parent) == "node_modules" or (
                    os.path.basename(parent).startswith("@")
                    and os.path.basename(os.path.dirname(parent)) == "node_modules")):
            pkg_name, version, bins = _npm_manifest(current)
            if pkg_name and (not bins or name in bins):
                return pkg_name, version, _prefix_of_modules(current), bins
        if parent == current:
            break
        current = parent

    # or the binary may be a shim in a prefix whose packages sit next to
    # it. Only the global layout counts — a project's own node_modules holds
    # local dependencies, and those are none of the app's business.
    current = os.path.abspath(path_dir)
    for _ in range(4):
        for modules in (os.path.join(current, "lib", "node_modules"),):
            if not os.path.isdir(modules):
                continue
            try:
                entries = sorted(os.listdir(modules))
            except OSError:
                continue
            for entry in entries:
                if entry.startswith("."):
                    continue
                candidates = []
                if entry.startswith("@"):
                    scope = os.path.join(modules, entry)
                    try:
                        candidates = [os.path.join(scope, sub)
                                      for sub in sorted(os.listdir(scope))]
                    except OSError:
                        candidates = []
                else:
                    candidates = [os.path.join(modules, entry)]
                for pkg_dir in candidates:
                    pkg_name, version, bins = _npm_manifest(pkg_dir)
                    if pkg_name and name in bins:
                        return pkg_name, version, current, bins
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return None, None, "", {}


def _under_home(path):
    """Only packages inside the user's own home can be updated without root.

    The system npm lives in /usr/local — letting the app "upgrade" it would
    mean replacing the very tool that performs the upgrade.
    """
    if not path:
        return False
    home = os.path.expanduser("~")
    return path == home or path.startswith(home + os.sep)


def scan_cargo():
    """Rust tools installed by cargo.

    ~/.cargo/.crates.toml is written by cargo itself, so it is the
    authoritative list of what is installed and at which version.
    """
    packages = {}
    manifest = os.path.expanduser("~/.cargo/.crates.toml")
    try:
        with open(manifest, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return packages
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith('"') or "=" not in line:
            continue
        left, _, right = line.partition("=")
        try:
            spec = left.strip().strip('"')
            name, version = spec.split(" ", 1)
            version = version.split(" ", 1)[0]
        except ValueError:
            continue
        bins = []
        right = right.strip()
        if right.startswith("[") and right.endswith("]"):
            for item in right[1:-1].split(","):
                item = item.strip().strip('"')
                if item:
                    bins.append(item)
        packages[name] = {
            "manager": "cargo",
            "version": version,
            "bins": bins,
            "bin_dir": os.path.expanduser("~/.cargo/bin"),
        }
    return packages


def scan_go():
    """Go tools installed with "go install".

    The module and its version are embedded in the binary itself, so
    "go version -m" is the authoritative source.
    """
    packages = {}
    gobin = os.path.expanduser("~/go/bin")
    if not os.path.isdir(gobin):
        return packages
    for entry in sorted(os.listdir(gobin)):
        path = os.path.join(gobin, entry)
        if not os.path.isfile(path):
            continue
        code, out, _ = _run(["go", "version", "-m", path], timeout=15, env=enriched_env())
        if code != 0:
            continue
        module = version = None
        for line in out.splitlines():
            fields = line.strip().split("\t")
            if len(fields) >= 2 and fields[0] == "mod":
                module = fields[1].strip()
                if len(fields) >= 3:
                    version = fields[2].strip()
                break
        if module:
            packages[module] = {
                "manager": "go",
                "version": (version or "").lstrip("v") or None,
                "bins": [entry],
                "bin_dir": gobin,
            }
    return packages


def scan_gem():
    """Ruby gems installed for the user."""
    packages = {}
    for gems_dir in glob.glob(os.path.expanduser("~/.gem/ruby/*/gems")):
        for entry in sorted(os.listdir(gems_dir)):
            if "-" not in entry:
                continue
            name, _, version = entry.rpartition("-")
            if not name or not version:
                continue
            bin_dir = os.path.join(gems_dir, entry, "bin")
            bins = []
            if os.path.isdir(bin_dir):
                bins = sorted(os.listdir(bin_dir))
            packages[name] = {
                "manager": "gem",
                "version": version,
                "bins": bins,
                "bin_dir": os.path.join(gems_dir, entry, "bin"),
            }
    return packages


def classify(name, real_path, path_dir, brew_prefix, npm_root, pip_bins,
             uv_names=None, own_bins=None):
    """Decide which package manager owns a binary."""
    if brew_prefix and real_path.startswith(os.path.join(brew_prefix, "Cellar") + os.sep):
        parts = real_path[len(os.path.join(brew_prefix, "Cellar")) + 1:].split(os.sep)
        if len(parts) >= 2:
            return "brew", parts[0], parts[1]
    if npm_root and real_path.startswith(npm_root + os.sep):
        rest = real_path[len(npm_root) + 1:].split(os.sep)
        if rest[0].startswith("@") and len(rest) >= 2:
            return "npm", rest[0] + "/" + rest[1], None
        if rest:
            return "npm", rest[0], None
    for uv_dir, uv_name in (uv_names or {}).items():
        if real_path.startswith(uv_dir + os.sep):
            return "uv", uv_name, None
    # cargo / go / gem: the binary has to sit in that tool's own bin
    # directory, otherwise a hand-written script of the same name would be
    # attributed to the package manager
    for manager_name, mapping in (own_bins or {}).items():
        hit = mapping.get(name)
        if hit and os.path.dirname(real_path) == hit[0]:
            return manager_name, hit[1], None
    # a pip console script only counts when it actually lives in that
    # distribution's bin dir — a hand-written script named "idna" is not pip's
    pip_match = pip_bins.get(name)
    if pip_match and os.path.dirname(real_path) == pip_match[0]:
        return "pip", pip_match[1], None
    if path_dir in SYSTEM_DIRS or path_dir.startswith("/System/") \
            or path_dir.startswith("/Library/Apple/") \
            or path_dir.startswith("/var/run/com.apple.security.cryptexd/"):
        return "system", None, None
    return "manual", None, None


HISTORY_FILES = [
    "~/.zsh_history",
    "~/.bash_history",
    "~/.zhistory",
    "~/.local/share/fish/fish_history",
    "~/.config/fish/fish_history",
]

# wrappers that appear before the real command in a history line
HISTORY_WRAPPERS = {"sudo", "nohup", "command", "exec", "time", "builtin", "xargs", "env"}


def _history_commands(line):
    """The command name(s) a single history line refers to."""
    text = line.strip()
    if not text:
        return []
    # zsh extended history: ": 1699999999:0;command"
    if text.startswith(": "):
        _, _, text = text.partition(";")
        text = text.strip()
    # fish: "- command" or "cmd: command"
    if text.startswith("- "):
        text = text[2:].strip()
    elif ": " in text and text.split(": ", 1)[0].isalpha():
        text = text.split(": ", 1)[1].strip()

    words = text.split()
    while words:
        head = words[0]
        if "=" in head and not head.startswith("-"):
            words = words[1:]           # VAR=value command
            continue
        if head in HISTORY_WRAPPERS:
            words = words[1:]
            continue
        break
    if not words:
        return []
    name = os.path.basename(words[0])
    if not name or name.startswith("-"):
        return []
    return [name]


def shell_usage():
    """How often the user has actually run each command.

    Read from the local shell history files — the strongest available signal
    for "this one matters to me". Nothing leaves the machine.
    """
    counts = {}
    for candidate in HISTORY_FILES:
        path = os.path.expanduser(candidate)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    for name in _history_commands(line):
                        counts[name] = counts.get(name, 0) + 1
        except OSError:
            continue
    return counts


def _is_formula_main(command, formula):
    """Is this binary the one the Homebrew formula is named after?"""
    base = formula.split("@")[0]
    if command == formula or command == base:
        return True
    # formulae sometimes ship a versioned alias next to the real one
    for suffix in ("-3.8", "-3.9", "-3.10", "-3.11", "-3.12", "-3.13", "-5.34"):
        if command == base + suffix:
            return True
    return False


def scan():
    """Full inventory of the machine's CLIs."""
    inv = Inventory()
    venvs = _discover_venvs()
    path_dirs = effective_path([os.path.join(v, "bin") for v in venvs])
    inv.dirs = [d for d, _ in path_dirs]
    inv.dir_details = [{"path": d, "on_path": on} for d, on in path_dirs]

    brew_prefix, brew_pkgs = scan_brew()
    npm_root, npm_pkgs = scan_npm()
    pip_pkgs = scan_pip(venvs)
    uv_pkgs = scan_uv()
    cargo_pkgs = scan_cargo()
    go_pkgs = scan_go()
    gem_pkgs = scan_gem()
    usage = shell_usage()
    for name, desc in descriptions.brew_descriptions(brew_pkgs).items():
        if desc and name in brew_pkgs:
            brew_pkgs[name]["description"] = desc

    # script name -> (bin dir, package): the bin dir is what makes the
    # attribution trustworthy
    pip_bin_map = {}
    for pkg, meta in pip_pkgs.items():
        for binary in meta.get("bins", {}):
            pip_bin_map[binary] = (meta.get("bin_dir"), pkg)
    uv_names = {}
    for pkg_name, meta in uv_pkgs.items():
        uv_names[meta.get("tool_dir") or meta["path"]] = pkg_name
    # binary -> (bin dir, package) for the toolchains that install into
    # their own directory
    own_bins = {}
    for manager_name, table in (("cargo", cargo_pkgs), ("go", go_pkgs),
                                ("gem", gem_pkgs)):
        mapping = {}
        for pkg, meta in table.items():
            for binary in meta.get("bins", []):
                mapping[binary] = (meta.get("bin_dir"), pkg)
        own_bins[manager_name] = mapping

    effective_seen = {}
    for directory, on_path in path_dirs:
        if not os.path.isdir(directory):
            continue
        try:
            entries = sorted(os.listdir(directory))
        except OSError:
            continue
        for entry in entries:
            full = os.path.join(directory, entry)
            if not os.path.isfile(full) and not os.path.islink(full):
                continue
            if not _is_executable(full):
                continue
            try:
                real_path = os.path.realpath(full)
            except OSError:
                real_path = full
            broken = not os.path.exists(real_path)
            manager, package, cellar_version = classify(
                entry, real_path, directory, brew_prefix, npm_root, pip_bin_map,
                uv_names, own_bins
            )
            if manager == "manual":
                # it may still be an npm package that was installed with a
                # custom prefix — then npm owns it and can update it
                pkg_name, pkg_version, pkg_prefix, pkg_bins = \
                    _npm_package_for_binary(entry, real_path, directory)
                if pkg_name and _under_home(pkg_prefix):
                    manager, package = "npm", pkg_name
                    if pkg_name not in npm_pkgs:
                        npm_pkgs[pkg_name] = {
                            "manager": "npm",
                            "version": pkg_version,
                            "path": os.path.join(pkg_prefix, "lib",
                                                 "node_modules", pkg_name),
                            "bins": pkg_bins,
                            "prefix": pkg_prefix,
                        }
            if entry.endswith(".bak") and manager == "manual":
                manager = "backup"
            version = cellar_version
            if not version and package:
                if manager == "npm":
                    version = npm_pkgs.get(package, {}).get("version")
                elif manager == "pip":
                    version = pip_pkgs.get(package, {}).get("version")
                elif manager == "uv":
                    version = uv_pkgs.get(package, {}).get("version")
                elif manager == "cargo":
                    version = cargo_pkgs.get(package, {}).get("version")
                elif manager == "go":
                    version = go_pkgs.get(package, {}).get("version")
                elif manager == "gem":
                    version = gem_pkgs.get(package, {}).get("version")
            try:
                if broken:
                    # the target is gone: what is left on disk is the
                    # symlink itself, so report the link's own size
                    st = os.lstat(full)
                else:
                    st = os.stat(real_path)
                size, mtime = st.st_size, st.st_mtime
            except OSError:
                size, mtime = 0, 0.0
            record = {
                "name": entry,
                "path": full,
                "target": real_path,
                "dir": directory,
                "manager": manager,
                "package": package,
                "version": version,
                "size": size,
                "mtime": mtime,
                "symlink": os.path.islink(full),
                "broken": broken,
                "system": manager == "system",
                "group": group_label(directory),
                "on_path": on_path,
                # how often the user has actually run it, and whether it is
                # something they installed on purpose
                "usage": usage.get(entry, 0),
                "installed": manager != "system",
                # always present: clients read it unconditionally
                "off_path": not on_path,
            }
            # The unit of management is the package, not the binary: ffmpeg
            # ships 45 commands and "brew upgrade ffmpeg" moves them all.
            # Commands that no package owns group by their own name.
            if manager == "manual":
                group_id = "manual:" + entry
                group_name = entry
            elif package:
                group_id = "%s:%s" % (manager, package)
                group_name = package
            else:
                group_id = "%s:%s" % (manager, entry)
                group_name = entry
            record["group_id"] = group_id
            record["group_name"] = group_name
            package_meta = {}
            if package:
                package_meta = {
                    "brew": brew_pkgs, "npm": npm_pkgs,
                    "pip": pip_pkgs, "uv": uv_pkgs,
                }.get(manager, {}).get(package, {})
            description, description_source = descriptions.describe(
                entry, full, manager, package_meta)
            # A Homebrew formula can ship a dozen binaries with very different
            # purposes (ffmpeg installs ffprobe, ffplay, avisynth helpers...).
            # The formula's blurb describes the package, so only hand it to the
            # binary that carries the formula's name; the rest get labelled.
            if (manager == "brew" and package and description_source == "metadata"
                    and not _is_formula_main(entry, package)):
                description = "Homebrew 包 %s 提供的命令：%s" % (package, description)
            record["description"] = description
            record["description_source"] = description_source
            if not on_path:
                # installed in a known location, but not on the PATH: the
                # user cannot run it by name, so it is neither effective nor
                # shadowing anything
                record["shadowed"] = False
                record["effective"] = False
                inv.clis.append(record)
                continue
            # the first directory on the PATH wins; later ones are shadowed
            if entry in effective_seen:
                record["shadowed"] = True
                record["shadowed_by"] = effective_seen[entry]
                record["effective"] = False
            else:
                record["shadowed"] = False
                record["effective"] = True
                effective_seen[entry] = full
            inv.clis.append(record)

    inv.packages = {
        "brew": {k: v for k, v in brew_pkgs.items()},
        "npm": {k: v for k, v in npm_pkgs.items()},
        "pip": {k: v for k, v in pip_pkgs.items()},
        "cargo": {k: v for k, v in cargo_pkgs.items()},
        "go": {k: v for k, v in go_pkgs.items()},
        "gem": {k: v for k, v in gem_pkgs.items()},
        "uv": {k: v for k, v in uv_pkgs.items()},
    }
    return inv


def detect_version(path, timeout=6):
    """Ask a single binary for its version. Used on demand, never in bulk.

    The whole binary gets one time budget, not one per flag, and the child
    runs in its own process group so a timeout also takes its children down.
    """
    deadline = time.monotonic() + timeout
    for flag in VERSION_ARG_FLAGS:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        code, out, err = _run([path, flag], timeout=remaining, env=enriched_env())
        text = (out or err).strip()
        if code != 0 or not text:
            continue
        # A flag that is not a version flag often still succeeds and prints
        # something else entirely: a directory listing, an environment dump.
        # A large or multi-line output is never a version number — and it may
        # leak unrelated data into the UI.
        if len(text) > 500 or len(text.splitlines()) > 5:
            continue
        # the version has to stand on its own, otherwise "1.2" out of
        # "pkg1.2" or out of a path would be taken for a version
        for line in text.splitlines():
            match = VERSION_TOKEN.search(line)
            if match:
                return match.group(0)
    return None


if __name__ == "__main__":
    data = scan().to_dict()
    print(json.dumps(data, indent=2, ensure_ascii=False))
