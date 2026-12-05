#!/usr/bin/env python3
"""Core unit tests for CLI Manager (Python stdlib only)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import jobs
import pkgmgr
import server


class VersionComparisonTests(unittest.TestCase):
    def test_semver_core_and_padding(self):
        self.assertEqual(pkgmgr.compare_versions("1.0", "1.0.0"), 0)
        self.assertEqual(pkgmgr.compare_versions("v2.3.1", "2.3.1"), 0)
        self.assertEqual(pkgmgr.compare_versions("1.2.3+build.1", "1.2.3"), 0)
        self.assertTrue(pkgmgr.is_newer("1.10.0", "1.9.9"))
        self.assertFalse(pkgmgr.is_newer("1.9.9", "1.10.0"))

    def test_semver_prerelease_precedence(self):
        # Release outranks its prerelease
        self.assertEqual(pkgmgr.compare_versions("1.2.0", "1.2.0-alpha"), 1)
        self.assertEqual(pkgmgr.compare_versions("1.2.0-stable", "1.2.0"), -1)
        # SemVer 2.0.0 §11.4.3: numeric identifiers always have lower precedence than alphanumeric
        self.assertEqual(pkgmgr.compare_versions("1.0.0-1", "1.0.0-alpha"), -1)
        self.assertEqual(pkgmgr.compare_versions("1.0.0-alpha", "1.0.0-1"), 1)
        self.assertEqual(pkgmgr.compare_versions("1.0.0-alpha.2", "1.0.0-alpha.10"), -1)


class PackagePlanTests(unittest.TestCase):
    def test_safe_package_and_module(self):
        self.assertEqual(pkgmgr.safe_package("vercel"), "vercel")
        self.assertEqual(pkgmgr.safe_package("@larksuite/cli"), "@larksuite/cli")
        self.assertEqual(pkgmgr.safe_package("openssl@3"), "openssl@3")
        with self.assertRaises(RuntimeError):
            pkgmgr.safe_package("--evil-flag")
        with self.assertRaises(RuntimeError):
            pkgmgr.safe_module("../escape")

    def test_update_and_uninstall_plans(self):
        self.assertEqual(
            pkgmgr.update_plan("npm", "vercel", prefix="/tmp/npm"),
            ["npm", "install", "-g", "vercel@latest", "--prefix", "/tmp/npm"],
        )
        self.assertEqual(
            pkgmgr.uninstall_plan("cargo", "ripgrep"),
            ["cargo", "uninstall", "ripgrep"],
        )
        self.assertEqual(
            pkgmgr.uninstall_plan("pip", "httpie", scope="user"),
            ["pip3", "uninstall", "-y", "httpie"],
        )
        self.assertIsNone(pkgmgr.uninstall_plan("go", "github.com/user/tool"))


class JobManagerAndServerTests(unittest.TestCase):
    def test_create_if_idle_atomic_mutex(self):
        jm = jobs.JobManager()
        j1, busy1 = jm.create_if_idle("update", "u1", server.MUTATING_JOB_KINDS)
        self.assertIsNotNone(j1)
        self.assertIsNone(busy1)

        # Second mutating job is rejected while j1 is pending/running
        j2, busy2 = jm.create_if_idle("update-all", "u2", server.MUTATING_JOB_KINDS)
        self.assertIsNone(j2)
        self.assertIs(busy2, j1)

        # Non-conflicting read-only job is still allowed
        j_check, busy_check = jm.create_if_idle("check", "c1", set())
        self.assertIsNotNone(j_check)
        self.assertIsNone(busy_check)

        # After completion, a new mutating job succeeds
        with j1._lock:
            j1.status = "done"
        j3, busy3 = jm.create_if_idle("uninstall", "u3", server.MUTATING_JOB_KINDS)
        self.assertIsNotNone(j3)
        self.assertIsNone(busy3)

    def test_as_bool(self):
        self.assertFalse(server._as_bool("false"))
        self.assertFalse(server._as_bool("0"))
        self.assertFalse(server._as_bool(False))
        self.assertTrue(server._as_bool("true"))
        self.assertTrue(server._as_bool(True))

    def test_update_all_explicit_empty_list(self):
        job = jobs.Job("update-all", "empty")
        res = server.action_update_all(job, items=[])
        self.assertEqual(res, {"succeeded": [], "failed": [], "total": 0})

    def test_in_inventory_rejects_unknown_package(self):
        self.assertFalse(
            server._in_inventory("npm", "__nonexistent_package_for_test__", None)
        )


if __name__ == "__main__":
    unittest.main()
