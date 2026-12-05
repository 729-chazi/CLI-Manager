#!/usr/bin/env python3
"""
server — 本地 HTTP 服务：静态前端 + JSON API。

只监听 127.0.0.1，不对外暴露。
"""
import json
import mimetypes
import os
import posixpath
import subprocess
import threading
import uuid
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jobs as jobmod
import netproxy
import pkgmgr
import scanner

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

FAVORITES_PATH = os.path.expanduser(
    "~/Library/Application Support/CLI Manager/favorites.json")

# Versions that had to be asked for directly, kept on disk so that a rescan
# does not throw them away again.
VERSIONS_PATH = os.path.expanduser(
    "~/Library/Application Support/CLI Manager/versions-cache.json")

# Where the "make it callable" shortcut goes. It is already on the PATH of
# an interactive shell, so a symlink here is enough — no shell profile to
# edit, which is the whole point.
LINK_DIR = os.path.expanduser("~/.local/bin")

# The shortcuts this app created, so they can be cleaned up later.
LINKS_PATH = os.path.expanduser(
    "~/Library/Application Support/CLI Manager/path-links.json")


def _load_favorites():
    try:
        with open(FAVORITES_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, list):
            return {str(item) for item in data}
    except (OSError, ValueError):
        pass
    return set()


def _as_bool(value):
    """Read a boolean that may arrive as a real bool or as a string.

    An older client sent the *string* "false", and bool("false") is True —
    that made it impossible to un-star a tool.
    """
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off", "none")
    return bool(value)


def _load_links():
    """Shortcuts this app created, keyed by the link path."""
    try:
        with open(LINKS_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except (OSError, ValueError):
        pass
    return {}


def _save_links(links):
    directory = os.path.dirname(LINKS_PATH)
    try:
        os.makedirs(directory, exist_ok=True)
        staging = "%s.%s.tmp" % (LINKS_PATH, uuid.uuid4().hex[:8])
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(staging, flags, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(links, handle, ensure_ascii=False, indent=1, sort_keys=True)
        except BaseException:
            try:
                os.unlink(staging)
            except OSError:
                pass
            raise
        os.replace(staging, LINKS_PATH)
    except OSError as exc:
        raise RuntimeError("无法保存快捷方式登记: %s" % exc)


def _load_version_cache():
    """Versions detected by running a binary, keyed by its real path."""
    try:
        with open(VERSIONS_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except (OSError, ValueError):
        pass
    return {}


def _save_version_cache(cache):
    directory = os.path.dirname(VERSIONS_PATH)
    try:
        os.makedirs(directory, exist_ok=True)
        # A staging name of its own for every write: with a shared name one
        # thread can publish the other's half-written file and truncate the
        # cache for everybody.
        staging = "%s.%s.tmp" % (VERSIONS_PATH, uuid.uuid4().hex[:8])
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(staging, flags, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(cache, handle, ensure_ascii=False, indent=1, sort_keys=True)
        except BaseException:
            try:
                os.unlink(staging)
            except OSError:
                pass
            raise
        os.replace(staging, VERSIONS_PATH)
    except OSError as exc:
        raise RuntimeError("无法保存版本缓存: %s" % exc)


def _inode(path):
    """The inode of a file — a replaced file gets a new one even when the
    size and the modification time were preserved."""
    try:
        return os.stat(path).st_ino
    except OSError:
        return None


def _apply_version_cache(inventory, cache):
    """Fill in versions that were detected earlier.

    A binary no package manager owns has no metadata to read, so its version
    has to be asked for directly. That answer is cached on disk — otherwise
    every rescan would wipe it and the column would fall back to "—".
    """
    stale = []
    for cli in inventory.clis:
        if cli.get("version"):
            continue
        key = cli.get("target") or cli.get("path")
        entry = cache.get(key)
        if not entry:
            continue
        version = entry.get("version")
        if not version:
            continue
        # the file was replaced (an upgrade) — the cached answer is outdated
        if entry.get("mtime") is not None and \
                abs((cli.get("mtime") or 0.0) - entry["mtime"]) > 0.5:
            stale.append(key)
            continue
        if entry.get("size") is not None and entry["size"] != (cli.get("size") or 0):
            stale.append(key)
            continue
        ino = entry.get("ino")
        if ino is not None:
            current = _inode(cli.get("path"))
            if current is not None and current != ino:
                stale.append(key)
                continue
        cli["version"] = version
    for key in stale:
        cache.pop(key, None)
    return len(stale)


def _save_favorites(favorites):
    directory = os.path.dirname(FAVORITES_PATH)
    try:
        os.makedirs(directory, exist_ok=True)
        # A staging name of its own for every write: with a shared name one
        # thread can publish the other's half-written file and truncate the
        # file for everybody.
        staging = "%s.%s.tmp" % (FAVORITES_PATH, uuid.uuid4().hex[:8])
        # O_EXCL|O_NOFOLLOW: never follow a symlink planted at the staging
        # path and never clobber a file that is already there
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(staging, flags, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(sorted(favorites), handle, ensure_ascii=False, indent=2)
        except BaseException:
            try:
                os.unlink(staging)
            except OSError:
                pass
            raise
        os.replace(staging, FAVORITES_PATH)
    except OSError as exc:
        raise RuntimeError("无法保存收藏: %s" % exc)


class AppState:
    def __init__(self):
        self.inventory = scanner.Inventory()
        self.job_manager = jobmod.JobManager()
        self.proxy = None
        self.latest = {}          # "manager:package" -> {"latest":..., "checked":...}
        self.favorites = _load_favorites()
        self.version_cache = _load_version_cache()
        self.links = _load_links()
        self.lock = threading.Lock()

    # ---- network -------------------------------------------------------
    def ensure_proxy(self):
        """Start the fake-IP-bypassing direct proxy on first use."""
        with self.lock:
            if self.proxy is None:
                self.proxy = netproxy.DirectProxy().start()
            return self.proxy

    def proxy_env(self):
        """Environment for subprocesses that need the network and full user PATH."""
        env = scanner.enriched_env()
        proxy = self.ensure_proxy()
        env.update(proxy.env())
        # drop anything inherited that would send traffic somewhere else
        env.pop("ALL_PROXY", None)
        env.pop("all_proxy", None)
        env.pop("FTP_PROXY", None)
        env.pop("ftp_proxy", None)
        return env

    def proxy_url(self):
        return self.ensure_proxy().url

    # ---- inventory ------------------------------------------------------
    def rescan(self):
        inventory = scanner.scan()
        self.apply_cache(inventory)
        self.inventory = inventory
        return inventory

    def apply_cache(self, inventory=None):
        """Re-apply the cached versions to the inventory."""
        inventory = inventory if inventory is not None else self.inventory
        stale = _apply_version_cache(inventory, self.version_cache)
        if stale:
            try:
                _save_version_cache(self.version_cache)
            except RuntimeError:
                pass
        return stale

    def cleanup_links(self):
        """Remove shortcuts whose target disappeared (the tool was uninstalled)."""
        removed = []
        with self.lock:
            for link, info in list(self.links.items()):
                target = info.get("target") or ""
                if target and not os.path.lexists(target):
                    try:
                        if os.path.islink(link):
                            os.unlink(link)
                    except OSError:
                        pass
                    self.links.pop(link, None)
                    removed.append(link)
            if removed:
                snapshot = dict(self.links)
        if removed:
            try:
                _save_links(snapshot)
            except RuntimeError:
                pass
        return removed

    def remember_version(self, cli, version):
        """Remember a version that had to be detected by running the binary.

        A probe that found nothing is remembered too (version = None), so the
        next run does not ask a binary that simply has no --version again.
        """
        key = cli.get("target") or cli.get("path")
        self.version_cache[key] = {
            "version": version,
            "mtime": cli.get("mtime") or 0.0,
            "size": cli.get("size") or 0,
            "ino": _inode(cli.get("path")),
        }
        if version:
            cli["version"] = version

    def probe_known(self, cli):
        """True when this binary was already probed and has not changed since."""
        key = cli.get("target") or cli.get("path")
        entry = self.version_cache.get(key)
        if not entry:
            return False
        if abs((entry.get("mtime") or 0.0) - (cli.get("mtime") or 0.0)) > 0.5:
            return False
        if (entry.get("size") or 0) != (cli.get("size") or 0):
            return False
        ino = entry.get("ino")
        if ino is not None:
            current = _inode(cli.get("path"))
            if current is not None and current != ino:
                return False
        return True

    def summary(self, groups=None):
        inv = self.inventory
        clis = inv.clis
        if groups is None:
            groups = _build_groups(clis, self.latest, self.favorites,
                                    packages=inv.packages, links=self.links)

        # The table lists packages, so every count here is a package count.
        effective = [g for g in groups if g["effective"]]
        shadowed = [g for g in groups if g["shadowed_count"]]
        # the same flag the clients use: the package cannot be run by name
        off_path = [g for g in groups if g["off_path"]]
        # The clients count upgradable packages over *every* group they can
        # show (a package outside the PATH can be upgradable too), so this
        # number has to use the same set — otherwise the overview tile and
        # the table disagree.
        upgradable = [g for g in groups if g["upgradable"]]

        by_manager = {}
        for g in effective:
            by_manager[g["manager"]] = by_manager.get(g["manager"], 0) + 1
        by_group = {}
        for g in effective:
            by_group[g["group"]] = by_group.get(g["group"], 0) + 1

        return {
            "total": len(effective),
            # how many raw commands those packages provide
            "commands": sum(g["effective_count"] for g in effective),
            "shadowed": len(shadowed),
            "off_path": len(off_path),
            "upgradable": len(upgradable),
            "favorites": sum(1 for g in effective if g["favorite"]),
            "used": sum(1 for g in effective if g["used"]),
            "installed": sum(1 for g in effective if g["installed"]),
            # false until the first update check has run — the UI shows
            # "checking" instead of a misleading zero
            "checked": bool(self.latest),
            "by_manager": by_manager,
            "by_group": by_group,
            "packages": {m: len(v) for m, v in inv.packages.items()},
            "generated_at": inv.generated_at,
            "proxy": self.proxy.url if self.proxy else None,
        }


STATE = AppState()


def _build_groups(clis, latest_map, favorites, packages=None, links=None):
    """Group commands into the packages that actually ship them.

    A Homebrew formula can provide dozens of commands (ffmpeg ships 45) and
    they are upgraded together with one command, so the package is the unit
    the user reasons about.
    """
    packages = packages or {}
    links = links or {}
    linked_targets = {info.get("target") for info in links.values()}
    groups = {}
    order = []
    # per package: the real files already counted, so a binary that several
    # command names share (python / python3) is not counted twice
    seen_targets = {}
    # per package: whether the version on record came from the copy that is
    # actually in effect
    version_is_effective = {}
    for cli in clis:
        gid = cli.get("group_id") or ("%s:%s" % (cli["manager"], cli["name"]))
        group = groups.get(gid)
        if group is None:
            group = groups[gid] = {
                "id": gid,
                "name": cli.get("group_name") or cli["name"],
                "manager": cli["manager"],
                "package": cli.get("package"),
                "version": cli.get("version"),
                "description": cli.get("description"),
                "latest": None,
                "upgradable": False,
                "command_count": 0,
                "used_count": 0,
                "effective": False,
                "shadowed": False,
                "off_path": False,
                # per-member counts: one group can hold both an effective and a
                # shadowed copy of the same name (e.g. adb in two folders),
                # so the flags alone would double-count
                "effective_count": 0,
                "shadowed_count": 0,
                "off_path_count": 0,
                "installed": cli.get("installed", True),
                "favorite": False,
                "group": cli.get("group") or "",
                # every command of this package is a dead symlink: the tool
                # is installed, but nothing it ships can be run
                "broken": False,
                # the owning package manager still knows this package
                "present": True,
                # a shortcut was created for it, so it is callable by name
                "linked": False,
                # on-disk footprint of the commands this package ships
                "size": 0,
                "commands": [],
            }
            order.append(gid)
        group["command_count"] += 1
        group["used_count"] += cli.get("usage") or 0
        if cli.get("effective", True):
            group["effective_count"] += 1
        if cli.get("shadowed", False):
            group["shadowed_count"] += 1
        if cli.get("off_path", False):
            group["off_path_count"] += 1
        group["effective"] = group["effective"] or cli.get("effective", True)
        group["shadowed"] = group["shadowed"] or cli.get("shadowed", False)
        group["off_path"] = group["off_path"] or cli.get("off_path", False)
        group["favorite"] = group["favorite"] or (cli["name"] in favorites)
        target = cli.get("target") or cli["path"]
        bucket = seen_targets.setdefault(gid, set())
        if target not in bucket:
            bucket.add(target)
            group["size"] += cli.get("size") or 0
        if cli.get("version"):
            # The same name installed in two directories is one group — the
            # version of the copy the user actually runs wins.
            if group["version"] is None:
                group["version"] = cli["version"]
                version_is_effective[gid] = bool(cli.get("effective", True))
            elif cli.get("effective", True) and not version_is_effective.get(gid):
                group["version"] = cli["version"]
                version_is_effective[gid] = True
        group["commands"].append({
            "name": cli["name"],
            "path": cli["path"],
            "target": cli.get("target"),
            "version": cli.get("version"),
            "usage": cli.get("usage") or 0,
            "description": cli.get("description"),
            "group": cli.get("group") or "",
            "manager": cli["manager"],
            "effective": cli.get("effective", True),
            "shadowed": cli.get("shadowed", False),
            "off_path": cli.get("off_path", False),
            "broken": cli.get("broken", False),
            "size": cli.get("size") or 0,
            "mtime": cli.get("mtime") or 0.0,
        })

    for gid in order:
        group = groups[gid]
        info = latest_map.get(gid) or {}
        group["latest"] = info.get("latest")
        if group["latest"] and group["version"]:
            group["upgradable"] = pkgmgr.is_newer(group["latest"], group["version"])
        group["used"] = group["used_count"] > 0
        # every command of the package is a dead link — the package is
        # installed, but nothing it ships can be run
        group["broken"] = bool(group["commands"]) and all(
            c.get("broken") for c in group["commands"])
        group["linked"] = any(c.get("path") in linked_targets
                                 for c in group["commands"])
        # "not on the PATH" means the package cannot be run by name — if one
        # of its commands is reachable (or a shortcut was created), it can
        has_effective = any(c.get("effective") for c in group["commands"])
        group["off_path"] = group["off_path"] and not has_effective
        package = group.get("package")
        if package and group["manager"] in packages:
            # the owning package manager does not know this package any more
            group["present"] = package in packages[group["manager"]]
    return [groups[gid] for gid in order]


# ---- actions -----------------------------------------------------------

def action_check_updates(job):
    proxy_url = STATE.proxy_url()
    env = STATE.proxy_env()
    results = {}
    job.write("检查 Homebrew formulae…")
    try:
        for entry in pkgmgr.brew_outdated(proxy_url=proxy_url, env=env):
            key = "brew:%s" % entry["name"]
            results[key] = {"latest": entry.get("latest"), "installed": entry.get("installed")}
        job.write("Homebrew 完成：%d 个可升级"
                  % len([k for k in results if k.startswith("brew:")]))
    except Exception as exc:  # noqa: BLE001
        # a brew hiccup (timeout, network) must not abort the whole check
        job.write("Homebrew 检查失败（已跳过）: %s" % exc)

    npm_packages = sorted(STATE.inventory.packages.get("npm", {}).items())
    pip_packages = sorted(STATE.inventory.packages.get("pip", {}).items())
    uv_packages = sorted(STATE.inventory.packages.get("uv", {}).items())
    cargo_packages = sorted(STATE.inventory.packages.get("cargo", {}).items())
    go_packages = sorted(STATE.inventory.packages.get("go", {}).items())
    gem_packages = sorted(STATE.inventory.packages.get("gem", {}).items())
    targets = [("npm", name) for name, _ in npm_packages]
    # every pip distribution, not only the ones with console scripts
    targets += [("pip", name) for name, _ in pip_packages]
    targets += [("uv", name) for name, _ in uv_packages]
    targets += [("cargo", name) for name, _ in cargo_packages]
    targets += [("go", name) for name, _ in go_packages]
    targets += [("gem", name) for name, _ in gem_packages]

    total = len(targets)
    job.set_progress(0, total)
    job.write("检查 %d 个包（npm / pip / uv / cargo / go / gem）…" % total)

    from concurrent.futures import ThreadPoolExecutor
    lock = threading.Lock()

    def check(item):
        manager, name = item
        try:
            if manager == "npm":
                latest = pkgmgr.latest_npm(name, proxy_url)
            elif manager == "uv":
                latest = pkgmgr.latest_uv(name, proxy_url)
            elif manager == "cargo":
                latest = pkgmgr.latest_crates_io(name, proxy_url)
            elif manager == "go":
                latest = pkgmgr.latest_go_module(name, proxy_url, env=env)
            elif manager == "gem":
                latest = pkgmgr.latest_gem(name, proxy_url, env=env)
            else:
                latest = pkgmgr.latest_pypi(name, proxy_url)
        except Exception:  # noqa: BLE001
            # a registry error must not read as "already up to date"
            return "%s:%s" % (manager, name), "error"
        return "%s:%s" % (manager, name), latest

    failed = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for key, latest in pool.map(check, targets):
            if latest == "error":
                failed += 1
            elif latest:
                results[key] = {"latest": latest}
            with lock:
                job.progress += 1
                job.write("已检查 %d/%d" % (job.progress, total))
    if failed:
        job.write("%d 个包查询失败（限流或网络问题），未计入" % failed)

    for name in pkgmgr.GITHUB_RELEASES:
        # One source being unreachable must not throw away the results of all
        # the other 120 lookups that already succeeded.
        try:
            latest = pkgmgr.latest_github(pkgmgr.GITHUB_RELEASES[name]["repo"],
                                          proxy_url)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            job.write("%s 的最新版查询失败: %s" % (name, exc))
            continue
        if latest:
            results["manual:%s" % name] = {"latest": latest}
        # these ship as loose binaries with no package metadata: ask them
        # directly. The answer is cached on disk, so a rescan does not lose
        # it — and it does not depend on the network lookup above.
        for cli in STATE.inventory.clis:
            if cli["name"] == name and not cli.get("version"):
                detected = scanner.detect_version(cli["path"])
                if detected:
                    STATE.remember_version(cli, detected)
                    job.write("%s 当前版本 %s" % (name, detected))

    try:
        _save_version_cache(STATE.version_cache)
    except RuntimeError as exc:
        job.write("版本缓存保存失败: %s" % exc)
    STATE.latest.update(results)
    upgradable_count = STATE.summary()["upgradable"]
    job.write("检查完成：共 %d 个可升级项" % upgradable_count)
    return results


def action_link_on_path(path):
    """Make a tool that is installed but not on the PATH callable by name.

    The point is that the user never has to edit a shell profile: a symlink
    in a directory that is already on the PATH does the same job, and it can
    be undone by deleting one file.
    """
    cli = None
    for item in STATE.inventory.clis:
        if item["path"] == path:
            cli = item
            break
    if cli is None:
        raise RuntimeError("该路径不在清单内")
    if cli.get("broken"):
        raise RuntimeError("这是失效的链接，链过去也跑不起来")
    if cli.get("effective"):
        raise RuntimeError("它已经在 PATH 上了")

    name = os.path.basename(path)
    if not name:
        raise RuntimeError("无法确定命令名")
    link = os.path.join(LINK_DIR, name)

    # the shortcut is only useful if its directory is on the PATH
    if LINK_DIR not in [os.path.expanduser(p) for p in scanner.login_path()]:
        raise RuntimeError("%s 不在 PATH 里，没法用它建快捷方式" % LINK_DIR)

    if os.path.lexists(link):
        try:
            same = os.path.realpath(link) == os.path.realpath(path)
        except OSError:
            same = False
        if not same:
            raise RuntimeError("%s 已经被别的文件占用了，不会覆盖它" % link)
        STATE.rescan()
        return {"ok": True, "link": link, "target": path, "name": name,
                "created": False}

    # a working command of the same name would be shadowed by the shortcut
    for item in STATE.inventory.clis:
        if (item["name"] == name and item.get("effective")
                and not item.get("broken")):
            raise RuntimeError("PATH 上已经有同名命令 %s，建快捷方式会遮蔽它"
                               % item["path"])

    try:
        os.makedirs(LINK_DIR, exist_ok=True)
        os.symlink(path, link)
    except OSError as exc:
        raise RuntimeError("创建快捷方式失败: %s" % exc)

    with STATE.lock:
        STATE.links[link] = {"target": path, "name": name}
        snapshot = dict(STATE.links)
    try:
        _save_links(snapshot)
    except RuntimeError:
        pass
    STATE.rescan()
    return {"ok": True, "link": link, "target": path, "name": name,
            "created": True}


def action_detect_versions(job):
    """Ask every binary without a package manager for its version.

    These ship as loose files, so there is no metadata to read — the only
    source is the binary itself. Running a binary is not something the app
    does on its own, so this is an explicit action the user triggers.
    The answers are cached on disk, so a rescan keeps them.
    """
    targets = []
    seen = set()
    for cli in STATE.inventory.clis:
        if cli.get("version") or cli.get("broken"):
            continue
        if cli.get("manager") != "manual":
            continue
        if STATE.probe_known(cli):
            continue
        key = cli.get("target") or cli.get("path")
        if key in seen:
            continue
        seen.add(key)
        targets.append(cli)

    job.set_progress(0, len(targets))
    job.write("探测 %d 个手工安装的工具…" % len(targets))
    found = 0
    lock = threading.Lock()

    def probe(cli):
        # one binary that blows up must not abandon the whole batch
        try:
            return cli, scanner.detect_version(cli["path"], timeout=5)
        except Exception as exc:  # noqa: BLE001
            job.write("%s 探测失败: %s" % (cli["name"], exc))
            return cli, None

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as pool:
        for cli, detected in pool.map(probe, targets):
            if detected:
                with lock:
                    STATE.remember_version(cli, detected)
                    found += 1
                job.write("%s → %s" % (cli["name"], detected))
            else:
                # remember the miss too, so the next run does not ask again
                with lock:
                    STATE.remember_version(cli, None)
            with lock:
                job.progress += 1

    try:
        _save_version_cache(STATE.version_cache)
    except RuntimeError as exc:
        job.write("版本缓存保存失败: %s" % exc)
    STATE.apply_cache()
    job.write("探测完成：%d / %d 个工具报出了版本" % (found, len(targets)))
    return {"detected": found, "total": len(targets)}


def _pip_scope(package):
    """Whether a pip package lives in the user site or the system site.

    The user site comes first on sys.path, so those must be upgraded with
    --user; a system-site package upgraded with --user would install a second
    copy under the home directory while the old system copy keeps winning.
    """
    user_root = os.path.expanduser("~/Library/Python")
    for name, meta in STATE.inventory.packages.get("pip", {}).items():
        if name != package:
            continue
        bin_dir = meta.get("bin_dir") or ""
        return "user" if bin_dir.startswith(user_root) else "system"
    return "user"


def _npm_prefix(package):
    """The prefix an npm package was installed into.

    A package installed with a custom prefix (npm i -g @larksuite/cli --prefix
    ~/.lark-cli) has to be upgraded in place — otherwise npm would install a
    second copy into the global prefix and the old one would keep winning.
    """
    meta = STATE.inventory.packages.get("npm", {}).get(package) or {}
    return meta.get("prefix")


def _pip_tools(package):
    """The pip and python that own this package (a venv has its own)."""
    meta = STATE.inventory.packages.get("pip", {}).get(package) or {}
    return meta.get("pip"), meta.get("python")


def action_remove_broken(path):
    """Delete a dead symlink left behind by an uninstalled package.

    Only the link is removed — whatever it pointed at is left alone.
    """
    cli = None
    for item in STATE.inventory.clis:
        if item["path"] == path:
            cli = item
            break
    if cli is None:
        raise RuntimeError("该路径不在清单内")
    if not cli.get("broken"):
        raise RuntimeError("它没有损坏，不用删")
    if not os.path.islink(path):
        raise RuntimeError("这是普通文件而不是失效的链接，要不要删由你决定")
    try:
        os.unlink(path)
    except OSError as exc:
        raise RuntimeError("删除失败: %s" % exc)
    STATE.rescan()
    return {"ok": True, "path": path}


def action_update(job, manager, package, name):
    env = STATE.proxy_env()
    scope = _pip_scope(package) if manager == "pip" else None
    prefix = _npm_prefix(package) if manager == "npm" else None
    pip, python = _pip_tools(package) if manager == "pip" else (None, None)
    outcome = pkgmgr.run_update(manager, package, name=name, job=job, env=env,
                                 proxy_url=STATE.proxy_url(), scope=scope,
                                 prefix=prefix, pip=pip, python=python)
    STATE.rescan()
    return outcome


MUTATING_JOB_KINDS = {"update", "update-all", "uninstall"}


def _in_inventory(manager, package, name):
    """Verify the requested package/tool actually exists in the current inventory."""
    if not isinstance(manager, str) or not manager:
        return False
    if package is not None and not isinstance(package, str):
        return False
    if name is not None and not isinstance(name, str):
        return False
    for cli in STATE.inventory.clis:
        if cli.get("manager") != manager:
            continue
        if package and cli.get("package") == package:
            return True
        if not package and name and cli.get("name") == name:
            return True
    return False


def action_update_all(job, items=None):
    """Upgrade multiple packages sequentially with per-package error isolation."""
    if items is None:
        groups = _build_groups(
            STATE.inventory.clis, STATE.latest, STATE.favorites,
            packages=STATE.inventory.packages, links=STATE.links,
        )
        items = [
            {"manager": g["manager"], "package": g.get("package"), "name": g["name"]}
            for g in groups
            if g.get("upgradable") and not g.get("broken")
        ]
    total = len(items)
    if total == 0:
        job.write("当前没有可升级的工具")
        return {"succeeded": [], "failed": [], "total": 0}

    env = STATE.proxy_env()
    proxy_url = STATE.proxy_url()
    job.set_progress(0, total)
    job.write("准备依次升级 %d 个工具…" % total)

    succeeded = []
    failed = []
    for idx, item in enumerate(items, start=1):
        label = "#%d" % idx
        try:
            if not isinstance(item, dict):
                raise RuntimeError("无效的升级项")
            manager = item.get("manager")
            package = item.get("package")
            name = item.get("name") or package or manager
            label = str(package or name or label)
            job.write("─── [%d/%d] 正在升级 %s（%s）───" % (idx, total, label, manager))
            scope = _pip_scope(package) if manager == "pip" else None
            prefix = _npm_prefix(package) if manager == "npm" else None
            pip, python = _pip_tools(package) if manager == "pip" else (None, None)
            pkgmgr.run_update(
                manager, package, name=name, job=job, env=env,
                proxy_url=proxy_url, scope=scope, prefix=prefix,
                pip=pip, python=python,
            )
            succeeded.append(label)
            job.write("✓ %s 升级成功" % label)
        except Exception as exc:  # noqa: BLE001
            failed.append({"name": label, "error": str(exc)})
            job.write("✗ %s 升级失败: %s" % (label, exc))
        job.set_progress(idx, total)

    job.write("正在重新扫描本机工具清单…")
    STATE.rescan()
    summary_line = "全部升级结束：成功 %d 个，失败 %d 个" % (len(succeeded), len(failed))
    job.write(summary_line)
    if failed and not succeeded:
        first_err = failed[0]["error"]
        raise RuntimeError("%s（首个错误：%s）" % (summary_line, first_err))
    return {"succeeded": succeeded, "failed": failed, "total": total}


def action_uninstall(job, manager, package, name):
    scope = _pip_scope(package) if manager == "pip" else None
    prefix = _npm_prefix(package) if manager == "npm" else None
    pip, python = _pip_tools(package) if manager == "pip" else (None, None)
    argv = pkgmgr.uninstall_plan(manager, package, name, scope=scope,
                                 prefix=prefix, pip=pip, python=python)
    if not argv:
        raise RuntimeError("%s 没有可用的卸载通道" % (package or name))
    job.write("$ %s" % " ".join(argv))
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, env=STATE.proxy_env(), timeout=900)
    except FileNotFoundError:
        raise RuntimeError("找不到命令 '%s'（请确认已安装且在 PATH 中）" % argv[0])
    for line in (proc.stdout or "").splitlines():
        job.write(line)
    if proc.returncode != 0:
        for line in (proc.stderr or "").splitlines():
            job.write(line)
        raise RuntimeError("卸载失败，退出码 %d" % proc.returncode)
    for link in STATE.cleanup_links():
        job.write("已移除快捷方式 %s" % link)
    STATE.rescan()
    return {"command": " ".join(argv)}


# ---- HTTP --------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "cli-manager"

    def log_message(self, fmt, *args):
        pass

    def _check_api_access(self):
        """Gate every API call: loopback Host, same-origin marker header, and
        no cross-site Origin.

        Without this, any web page the user visits could POST to
        http://127.0.0.1:<port>/api/uninstall and drive the package managers.
        A custom request header forces a CORS preflight for cross-origin
        requests, and we never answer one — so the browser blocks them.
        """
        port = self.server.server_address[1]
        allowed_hosts = {
            "127.0.0.1:%d" % port, "localhost:%d" % port, "127.0.0.1", "localhost",
        }
        host = (self.headers.get("Host") or "").strip()
        if host not in allowed_hosts:
            self._send_json({"error": "仅允许本机访问"}, 403)
            return False
        if self.headers.get("X-CLI-Manager") != "1":
            self._send_json({"error": "缺少请求标识"}, 403)
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if origin and origin not in ("http://127.0.0.1:%d" % port,
                                     "http://localhost:%d" % port):
            self._send_json({"error": "跨来源请求被拒绝"}, 403)
            return False
        return True

    def _send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path):
        if not os.path.isfile(path):
            self.send_error(404, "not found")
            return
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as handle:
            body = handle.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if path.endswith(".html"):
            # the UI drives package managers; refuse to be framed so a hostile
            # page cannot clickjack an upgrade
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                "style-src 'self' 'unsafe-inline'; script-src 'self'; "
                "img-src 'self' data:")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            return {}
        if length <= 0:
            return {}
        if length > 1_000_000:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        route = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        if route.startswith("/api/") and not self._check_api_access():
            return

        if route in ("/", "/index.html"):
            return self._send_file(os.path.join(WEB_DIR, "index.html"))
        if route.startswith("/static/"):
            rel = posixpath.normpath(route[len("/static/"):]).lstrip("/")
            target = os.path.join(WEB_DIR, rel)
            # commonpath, not startswith: "websecret/" also starts with "web"
            root = os.path.abspath(WEB_DIR)
            try:
                if os.path.commonpath([os.path.abspath(target), root]) != root:
                    return self.send_error(403, "forbidden")
            except ValueError:
                return self.send_error(403, "forbidden")
            return self._send_file(target)

        if route == "/api/state":
            data = STATE.inventory.to_dict()
            # the flat command list is fully described by the groups, so it is
            # not sent — the payload was 1.8 MB because every command appeared
            # twice
            clis = data.pop("clis", [])
            # the package registry is only needed on the server (to tell an
            # installed package from a ghost), so it is not sent
            packages = data.pop("packages", None)
            groups = _build_groups(clis, STATE.latest, STATE.favorites, packages,
                                    STATE.links)
            data["groups"] = groups
            data["summary"] = STATE.summary(groups)
            data["latest"] = dict(STATE.latest)
            data["favorites"] = sorted(STATE.favorites)
            return self._send_json(data)

        if route == "/api/summary":
            return self._send_json(STATE.summary())

        if route == "/api/version":
            path = (query.get("path") or [""])[0]
            if not path:
                return self._send_json({"version": None}, 400)
            # only binaries that are actually in the inventory may be probed:
            # otherwise this endpoint would run any executable on the disk
            if not any(c["path"] == path for c in STATE.inventory.clis):
                return self._send_json({"version": None, "error": "该路径不在清单内"}, 400)
            value = scanner.detect_version(path)
            if value:
                # keep it: the next rescan would otherwise lose the answer
                for cli in STATE.inventory.clis:
                    if cli["path"] == path:
                        STATE.remember_version(cli, value)
                        break
                try:
                    _save_version_cache(STATE.version_cache)
                except RuntimeError:
                    pass
            return self._send_json({"version": value})

        if route == "/api/jobs":
            return self._send_json({"jobs": STATE.job_manager.list()})

        if route.startswith("/api/jobs/"):
            job = STATE.job_manager.get(route.rsplit("/", 1)[-1])
            if not job:
                return self._send_json({"error": "not found"}, 404)
            return self._send_json(job.to_dict())

        if route == "/api/favorites":
            return self._send_json({"favorites": sorted(STATE.favorites)})

        if route == "/api/proxy":
            try:
                url = STATE.proxy_url()
            except Exception as exc:  # noqa: BLE001
                return self._send_json({"url": None, "ok": False, "error": str(exc)}, 200)
            # prove the direct path actually resolves before claiming "ready"
            probe = STATE.ensure_proxy().probe()
            return self._send_json({"url": url, "ok": bool(probe.get("ok")), "probe": probe})

        return self.send_error(404, "not found")

    def do_POST(self):
        route = urllib.parse.urlparse(self.path).path
        if not self._check_api_access():
            return
        payload = self._body()

        if route == "/api/rescan":
            inv = STATE.rescan()
            return self._send_json({"ok": True, "summary": STATE.summary(),
                                    "generated_at": inv.generated_at})

        if route == "/api/check-updates":
            job = STATE.job_manager.create("check", "检查可升级项")
            STATE.job_manager.submit(job, lambda j: action_check_updates(j))
            return self._send_json({"job_id": job.id})

        if route == "/api/detect-versions":
            job = STATE.job_manager.create("detect", "探测缺失版本")
            STATE.job_manager.submit(job, lambda j: action_detect_versions(j))
            return self._send_json({"job_id": job.id})

        if route == "/api/update":
            manager = payload.get("manager")
            package = payload.get("package")
            name = payload.get("name")
            if not isinstance(manager, str) or not manager:
                return self._send_json({"error": "缺少 manager"}, 400)
            if not _in_inventory(manager, package, name):
                return self._send_json({"error": "目标工具不在当前清单中"}, 400)
            job, busy = STATE.job_manager.create_if_idle(
                "update", "升级 %s" % (package or name or manager), MUTATING_JOB_KINDS
            )
            if busy:
                return self._send_json({"error": "当前有变更任务正在执行（%s），请稍候" % busy.title}, 409)
            STATE.job_manager.submit(
                job,
                lambda j: action_update(j, manager, package, name),
            )
            return self._send_json({"job_id": job.id})

        if route == "/api/update-all":
            raw_items = payload.get("items")
            items = None
            if raw_items is not None:
                if not isinstance(raw_items, list):
                    return self._send_json({"error": "items 必须是数组"}, 400)
                cleaned = []
                seen_keys = set()
                for entry in raw_items:
                    if not isinstance(entry, dict):
                        return self._send_json({"error": "items 包含无效元素"}, 400)
                    mgr = entry.get("manager")
                    pkg = entry.get("package")
                    nm = entry.get("name")
                    if not _in_inventory(mgr, pkg, nm):
                        return self._send_json({"error": "包含不在当前清单中的工具：%s" % (pkg or nm or mgr)}, 400)
                    dedup_key = (mgr, pkg or nm)
                    if dedup_key in seen_keys:
                        continue
                    seen_keys.add(dedup_key)
                    cleaned.append({"manager": mgr, "package": pkg, "name": nm})
                items = cleaned
            if items is None:
                groups = _build_groups(
                    STATE.inventory.clis, STATE.latest, STATE.favorites,
                    packages=STATE.inventory.packages, links=STATE.links,
                )
                items = [
                    {"manager": g["manager"], "package": g.get("package"), "name": g["name"]}
                    for g in groups
                    if g.get("upgradable") and not g.get("broken")
                ]
            count_hint = len(items)
            title = "全部升级（%d 个工具）" % count_hint if count_hint else "全部升级"
            job, busy = STATE.job_manager.create_if_idle("update-all", title, MUTATING_JOB_KINDS)
            if busy:
                return self._send_json({"error": "当前有变更任务正在执行（%s），请稍候" % busy.title}, 409)
            STATE.job_manager.submit(job, lambda j: action_update_all(j, items))
            return self._send_json({"job_id": job.id})

        if route == "/api/favorites":
            name = (payload.get("name") or "").strip()
            if not name:
                return self._send_json({"error": "缺少 name"}, 400)
            if not any(c["name"] == name for c in STATE.inventory.clis):
                return self._send_json({"error": "该命令不在清单内"}, 400)
            want = _as_bool(payload.get("favorite", True))
            with STATE.lock:
                if want:
                    STATE.favorites.add(name)
                else:
                    STATE.favorites.discard(name)
                snapshot = set(STATE.favorites)
            try:
                _save_favorites(snapshot)
            except RuntimeError as exc:
                return self._send_json({"error": str(exc)}, 500)
            return self._send_json({"ok": True, "favorites": sorted(snapshot)})

        if route == "/api/remove-broken":
            path = (payload.get("path") or "").strip()
            if not path:
                return self._send_json({"error": "缺少 path"}, 400)
            try:
                return self._send_json(action_remove_broken(path))
            except RuntimeError as exc:
                return self._send_json({"error": str(exc)}, 400)

        if route == "/api/link-on-path":
            path = (payload.get("path") or "").strip()
            if not path:
                return self._send_json({"error": "缺少 path"}, 400)
            try:
                return self._send_json(action_link_on_path(path))
            except RuntimeError as exc:
                return self._send_json({"error": str(exc)}, 400)

        if route == "/api/reveal":
            path = (payload.get("path") or "").strip()
            if not path:
                return self._send_json({"error": "缺少 path"}, 400)
            if not any(c["path"] == path for c in STATE.inventory.clis):
                return self._send_json({"error": "该路径不在清单内"}, 400)
            proc = subprocess.run(["/usr/bin/open", "-R", path], capture_output=True, text=True)
            return self._send_json({"ok": proc.returncode == 0,
                                    "error": (proc.stderr or "").strip()})

        if route == "/api/uninstall":
            manager = payload.get("manager")
            package = payload.get("package")
            name = payload.get("name")
            if not isinstance(manager, str) or not manager:
                return self._send_json({"error": "缺少 manager"}, 400)
            if not _in_inventory(manager, package, name):
                return self._send_json({"error": "目标工具不在当前清单中"}, 400)
            job, busy = STATE.job_manager.create_if_idle(
                "uninstall", "卸载 %s" % (package or name or manager), MUTATING_JOB_KINDS
            )
            if busy:
                return self._send_json({"error": "当前有变更任务正在执行（%s），请稍候" % busy.title}, 409)
            STATE.job_manager.submit(
                job,
                lambda j: action_uninstall(j, manager, package, name),
            )
            return self._send_json({"job_id": job.id})

        return self.send_error(404, "not found")


def serve(host="127.0.0.1", port=8756):
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd
