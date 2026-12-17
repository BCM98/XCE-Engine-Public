"""Offline regression tests. Not evidence of an interactive desktop launch."""

from contextlib import redirect_stdout
from http.client import HTTPConnection
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "distribution")]
from distribution import browser43 as launcher, launcher42 as panel  # noqa: E402


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.url = "http://127.0.0.1:12345/" + "X" * 43 + "/"

    def test_only_own_loopback_shape(self):
        self.assertEqual(launcher.local(self.url)[0], 12345)
        for value in (
            self.url + ";bad",
            self.url.replace("12345", "65536"),
            self.url.replace("127.0.0.1", "attacker.invalid"),
            self.url.replace("http:", "file:"),
            self.url[:-2],
        ):
            with self.assertRaises(ValueError):
                launcher.open_default(value)

    def test_windows_association(self):
        with (
            patch.object(sys, "platform", "win32"),
            patch.object(os, "startfile", create=True) as start,
        ):
            self.assertTrue(launcher.open_default(self.url))
            start.assert_called_once_with(self.url, "open")

    def test_macos_default(self):
        with (
            patch.object(sys, "platform", "darwin"),
            patch.dict(os.environ, BROWSER="ignored"),
            patch.object(launcher, "mac_open", return_value=True) as native,
        ):
            self.assertTrue(launcher.open_default(self.url))
            native.assert_called_once_with(self.url)

    def test_no_browser_contract(self):
        stream = io.StringIO()
        with (
            patch.dict(os.environ, XCE_NO_BROWSER="1"),
            redirect_stdout(stream),
            patch.object(launcher, "open_default") as native,
        ):
            app = launcher.BrowserLaunch(self.url)
            app.start()
            app.start()
            app.close()
            native.assert_not_called()
        self.assertEqual(stream.getvalue().strip(), self.url)

    def test_no_dispatch_without_service(self):
        with (
            patch.object(launcher, "reachable", return_value=False),
            patch.object(launcher, "startup_failed") as alert,
            patch.object(launcher, "open_default") as native,
        ):
            app = launcher.BrowserLaunch(self.url)
            app._open()
            self.assertTrue(app.failed.is_set())
            alert.assert_called_once()
            native.assert_not_called()

    def test_no_second_open_when_handler_fails_or_page_stalls(self):
        for value in (False, True, OSError()):
            app = launcher.BrowserLaunch(self.url)
            with (
                patch.object(launcher, "reachable", return_value=True),
                patch.object(launcher, "open_default", side_effect=[value]) as native,
                patch.object(app.done, "wait", return_value=False),
                patch.object(launcher, "offer_copy") as offer,
            ):
                app._open()
            native.assert_called_once()
            offer.assert_called_once()

    def test_background_is_not_ready(self):
        app = launcher.BrowserLaunch(self.url)
        app.document("Chrome/")
        app.ready({"titleOK": True, "visible": False, "webdriver": False}, "Chrome/")
        self.assertFalse(app.done.is_set())

    def test_macos_decline_does_not_copy(self):
        with (
            patch.object(sys, "platform", "darwin"),
            patch.object(launcher.subprocess, "run") as run,
        ):
            run.return_value.returncode = 1
            launcher.offer_copy(self.url)
            self.assertEqual(run.call_count, 1)
            self.assertNotIn(self.url, str(run.call_args))

    def test_real_server_wait_and_same_origin_ack(self):
        ua = "Mozilla/5.0 Chrome/123"
        http_statuses = []
        exit_codes = []
        done = threading.Event()
        output = io.StringIO()

        def fake_os(url):
            # This intentionally blocks for the HTTP responses. The serving
            # thread must already be active and not blocked by browser startup.
            port, path = launcher.local(url)
            good = {"titleOK": True, "visible": True, "webdriver": False}

            def req(endpoint, payload=None, origin=None):
                conn = HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    headers = {
                        "User-Agent": ua,
                        "Origin": origin or f"http://127.0.0.1:{port}",
                        "X-XCE": "42",
                        "Content-Type": "application/json",
                    }
                    body = json.dumps(payload) if payload is not None else None
                    conn.request("GET" if body is None else "POST", path + endpoint, body, headers)
                    response = conn.getresponse()
                    response_body = response.read()
                    http_statuses.append(response.status)
                    return response_body
                finally:
                    conn.close()

            try:
                req("browser-ready", good)  # A ping is not a document.
                html = req("")
                if b"acknowledgeBrowser" not in html:
                    http_statuses.append(-1)
                req("browser-ready", good, "https://invalid.example")
                req("browser-ready", {**good, "titleOK": 1})
                req("browser-ready", good)
                req("browser-ready", good)  # Repeated beacon doesn't re-open.
                req("quit", {})
            finally:
                done.set()
            return True

        def server(root):
            try:
                panel._serve(
                    root,
                    {
                        "modules": ["CORE"],
                        "version": "trial",
                        "target": "Source",
                        "commit": "f" * 40,
                    },
                )
            except SystemExit as exc:
                exit_codes.append(exc.code)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "distribution").mkdir()
            for name in ("i18n43.js", "locale-legacy43.json", "locales43.json"):
                shutil.copyfile(ROOT / "distribution" / name, root / "distribution" / name)
            shutil.copyfile(ROOT / "distribution/launcher.html", root / "launcher.html")
            nonce = "a" * 32
            with (
                patch.object(Path, "home", return_value=root),
                patch.dict(
                    os.environ, XCE_HOME=str(root / "home"), XCE_BROWSER_QA=nonce, XCE_NO_BROWSER=""
                ),
                patch.object(launcher, "open_default", side_effect=fake_os) as opener,
                patch.object(launcher, "offer_copy") as fallback,
                redirect_stdout(output),
            ):
                worker = threading.Thread(target=server, args=(root,), daemon=True)
                worker.start()
                self.assertTrue(done.wait(10), "server did not respond")
                worker.join(5)
                self.assertFalse(worker.is_alive())
                opener.assert_called_once()
                fallback.assert_not_called()
            receipt = (root / (".xce-browser-" + nonce + ".json")).read_text()
            events = [json.loads(line) for line in receipt.splitlines()]
            self.assertEqual([x["event"] for x in events], ["dispatch", "document", "ready"])
            self.assertEqual(events[-1]["family"], "Chrome")
            self.assertNotIn("127.0.0.1", receipt + output.getvalue())
            # The server may exit before the client reads the quit response.
            self.assertEqual(http_statuses, [400, 200, 403, 400, 200, 200, 200])
            self.assertEqual(exit_codes, [0])


if __name__ == "__main__":
    unittest.main()
