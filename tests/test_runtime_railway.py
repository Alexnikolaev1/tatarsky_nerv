"""Tests for Railway/runtime auth and path overlay."""
from __future__ import annotations

import base64
import os
import tempfile
import unittest
from unittest import mock

from core.runtime import (
    apply_runtime_paths,
    auth_required,
    check_authorization,
    enable_schedule_from_env,
    ensure_board_security,
    health_payload,
)


class RuntimeAuthTests(unittest.TestCase):
    def test_local_no_password_ok(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            # clear cloud markers
            for k in list(os.environ):
                if k.startswith("RAILWAY") or k in (
                    "BOARD_PASSWORD", "BOARD_TOKEN", "ALLOW_INSECURE", "NERV_ENV", "PORT"
                ):
                    os.environ.pop(k, None)
            self.assertFalse(auth_required("127.0.0.1"))
            self.assertTrue(check_authorization(""))

    def test_basic_auth(self):
        with mock.patch.dict(
            os.environ,
            {"BOARD_USER": "editor", "BOARD_PASSWORD": "s3cret", "ALLOW_INSECURE": "0"},
            clear=False,
        ):
            raw = base64.b64encode(b"editor:s3cret").decode()
            self.assertTrue(check_authorization(f"Basic {raw}"))
            bad = base64.b64encode(b"editor:wrong").decode()
            self.assertFalse(check_authorization(f"Basic {bad}"))

    def test_bearer_token(self):
        with mock.patch.dict(os.environ, {"BOARD_TOKEN": "tok-abc", "BOARD_PASSWORD": ""}, clear=False):
            self.assertTrue(check_authorization("Bearer tok-abc"))
            self.assertTrue(check_authorization("", "tok-abc"))
            self.assertFalse(check_authorization("Bearer nope"))

    def test_public_bind_requires_secret(self):
        with mock.patch.dict(
            os.environ,
            {"NERV_ENV": "production", "BOARD_PASSWORD": "", "BOARD_TOKEN": "", "ALLOW_INSECURE": "0"},
            clear=False,
        ):
            with self.assertRaises(SystemExit):
                ensure_board_security("0.0.0.0")


class RuntimePathTests(unittest.TestCase):
    def test_nerv_home_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"NERV_HOME": tmp}, clear=False):
                cfg = {"general": {"data_dir": "data", "output_dir": "output", "log_dir": "logs"}}
                apply_runtime_paths(cfg)
                self.assertEqual(cfg["general"]["data_dir"], os.path.join(tmp, "data"))
                self.assertTrue(os.path.isdir(cfg["general"]["output_dir"]))

    def test_schedule_env(self):
        cfg: dict = {"schedule": {"enabled": False, "times": ["07:30"]}}
        with mock.patch.dict(
            os.environ,
            {"SCHEDULE_INLINE": "1", "SCHEDULE_TIMES": "08:00,19:00"},
            clear=False,
        ):
            enable_schedule_from_env(cfg)
            self.assertTrue(cfg["schedule"]["enabled"])
            self.assertEqual(cfg["schedule"]["times"], ["08:00", "19:00"])

    def test_health_payload(self):
        p = health_payload({"general": {"data_dir": "/data/data"}})
        self.assertTrue(p["ok"])
        self.assertEqual(p["service"], "tatarsky-nerv")


if __name__ == "__main__":
    unittest.main()
