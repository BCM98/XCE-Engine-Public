"""End-to-end smoke for a writable, clean V4.2 test installation with Studio and Factory.

Usage: python distribution/test-studio42.py /path/to/XCE [--python /path/to/python]
Creates and purges an isolated workspace; does not install dependencies or require admin.
"""

import argparse
import hashlib
import io
import json
import os
import queue
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zipfile import ZipFile


def fetch(url, action, payload=None, code=200, post=False):
    data = None
    headers = {}
    if post:
        data = b"" if payload is None else json.dumps(payload).encode()
        origin = urlsplit(url)
        headers = {"Origin": origin.scheme + "://" + origin.netloc, "X-XCE": "42"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
    try:
        with urlopen(Request(url + action, data=data, headers=headers), timeout=12) as res:
            assert res.status == code, (action, res.status)
            return res.read()
    except HTTPError as e:
        if code >= 400 and e.code == code:
            return e.read()
        raise


def decode_glb(raw):
    magic, version, size, count, tag = struct.unpack("<4sIII4s", raw[:20])
    assert (magic, version, size, tag) == (b"glTF", 2, len(raw), b"JSON")
    gltf = json.loads(raw[20 : 20 + count])
    assert gltf["skins"] and gltf["animations"]
    positions = [
        gltf["accessors"][p["attributes"]["POSITION"]]
        for mesh in gltf["meshes"]
        for p in mesh["primitives"]
    ]
    return [item.get("min", []) + item.get("max", []) for item in positions]


def verify_handoff(raw, glb, state):
    assert hashlib.sha256(raw).hexdigest() == state["handoff_sha256"]
    with ZipFile(io.BytesIO(raw)) as z:
        assert len(z.namelist()) == 5
        assert z.read("master.glb") == glb
        sums = z.read("SHA256SUMS").decode("ascii").splitlines()
        assert set(z.namelist()) == {line[66:] for line in sums} | {"SHA256SUMS"}
        for line in sums:
            h, file = line.split("  ", 1)
            assert hashlib.sha256(z.read(file)).hexdigest() == h
        record = json.loads(z.read("handoff.json"))
        assert record["glb_sha256"] == state["sha256"]
        assert record["engines"]["Unity"] == "NOT_RUN_IMPORT_GUIDE"


def smoke(url, work, test_factory=False):
    def call(action, payload=None):
        return json.loads(fetch(url, action, payload, post=True))

    assert call("studio-status")["enabled"], "Studio and Factory are required"
    studio = fetch(url, "demo/Studio.html")
    assert b'id="build3d"' in studio and b'id="builtGlb"' in studio
    assert b'id="builtHandoff"' in studio

    def render(width, factory=False):
        start = time.monotonic()
        if factory:
            call("factory", {"preset": "male", "hardware": "AUTO"})
            status, job_key = "status", "factory"
        else:
            call("studio-build", {"edit": {"profile": "male", "build": width}, "hardware": "AUTO"})
            status, job_key = "studio-status", "job"
        deadline = start + 600
        while time.monotonic() < deadline:
            state = call(status)[job_key]
            if state["state"] == "ready":
                break
            if state["state"] != "building":
                raise AssertionError((state, call("logs")))
            time.sleep(0.25)
        else:
            call("stop" if factory else "studio-stop")
            raise TimeoutError("workflow build exceeded 600 seconds")
        directory = state["directory"]
        assert re.fullmatch(r"[a-f0-9]{64}/", directory)
        path = "studio-assets/" + directory
        clip = fetch(url, path + "master.glb?download")
        assert hashlib.sha256(clip).hexdigest() == state["sha256"]
        assert fetch(url, path + "preview.png")[:8] == b"\x89PNG\r\n\x1a\n"
        bundle = fetch(url, path + "XCE-3D-Handoff.zip?download")
        verify_handoff(bundle, clip, state)
        return state, decode_glb(clip), round(time.monotonic() - start, 3)

    base_sample = fetch(url, "demo/male/master.glb")
    base, base_geometry, cold_latency = render(1.0)
    warm, warm_geometry, warm_latency = render(1.0)
    assert base["steps"] == {"master": "EXECUTED", "handoff": "EXECUTED"}
    assert warm["steps"] == {"master": "CACHED", "handoff": "CACHED"}
    assert warm["sha256"] == base["sha256"] and warm_geometry == base_geometry
    assert warm["handoff_sha256"] == base["handoff_sha256"]
    variation, edited, _ = render(1.08)
    assert variation["steps"] == {"master": "EXECUTED", "handoff": "EXECUTED"}
    assert base["sha256"] != variation["sha256"] and base_geometry != edited, "No geometry change"

    candidates = [
        x
        for x in work.glob("projects/workbench-*/*/data/XCE-3D-Handoff.zip")
        if hashlib.sha256(x.read_bytes()).hexdigest() == variation["handoff_sha256"]
    ]
    assert len(candidates) == 1
    candidates[0].write_bytes(b"intentionally damaged local smoke fixture")
    recovered, recovered_geometry, _ = render(1.08)
    assert recovered["steps"] == {"master": "CACHED", "handoff": "REBUILT"}
    assert recovered["handoff_sha256"] == variation["handoff_sha256"]
    assert recovered_geometry == edited
    assert fetch(url, "demo/male/master.glb") == base_sample, "Original changed"
    assert not any(p.exists() for p in (work / "out.glb", work / "master.glb"))
    print(
        json.dumps(
            {
                "cold_seconds": base["elapsed_seconds"],
                "warm_seconds": warm["elapsed_seconds"],
                "cold_observed_download_seconds": cold_latency,
                "warm_observed_download_seconds": warm_latency,
                "cold_steps": base["steps"],
                "warm_steps": warm["steps"],
                "edited_steps": variation["steps"],
                "recovery_steps": recovered["steps"],
                "profile": "male",
                "count": 4,
                "size": 256,
                "glb": base["sha256"],
                "handoff": base["handoff_sha256"],
            }
        )
    )
    if test_factory:
        factory, _, _ = render(1.0, factory=True)
        assert factory["steps"] == {
            "master": "EXECUTED",
            "handoff": "EXECUTED",
            "sprites": "EXECUTED",
        }
        print("PASS: direct Launcher Factory writes verified GLB, handoff and optional sprites")
    print("PASS: original unchanged, cold/warm/edit/recovery, previews and bundle hashes")
    return variation["sha256"]


def browser_smoke(url, executable, wanted_hash):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as session:
        browser = session.chromium.launch(
            executable_path=str(executable),
            headless=True,
            args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        )
        try:
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.context.on(
                "console", lambda msg: errors.append(msg.text) if msg.type == "error" else None
            )
            page.goto(url + "demo/Studio.html")
            page.locator("#view[data-frame]").wait_for()
            page.locator("#build3d:visible").wait_for()
            page.locator("#rigBones:visible").wait_for()
            assert page.locator("#rigBones").input_value() == "20"
            page.select_option("#rigBones", "56")
            page.click("#preset-creature")
            assert not page.locator("#rigBones").is_visible()
            page.click("#preset-male")
            assert page.locator("#rigBones").input_value() == "20"
            page.eval_on_selector(
                "#build",
                """slider => {
                slider.value = '1.08';
                slider.dispatchEvent(new Event('change', {bubbles:true}));
            }""",
            )
            page.click("#build3d")
            page.locator("#builtPanel:visible").wait_for(timeout=600_000)
            with page.expect_download() as item:
                page.click("#builtGlb")
            raw = Path(item.value.path()).read_bytes()
            assert decode_glb(raw) and hashlib.sha256(raw).hexdigest() == wanted_hash
            count = struct.unpack_from("<I", raw, 12)[0]
            gltf = json.loads(raw[20 : 20 + count])
            expected = str(len(gltf["skins"][0]["joints"])) + " "
            assert page.locator("#builtRigBones").inner_text().startswith(expected)
            with page.expect_download() as pack:
                page.click("#builtHandoff")
            with ZipFile(pack.value.path()) as archive:
                assert hashlib.sha256(archive.read("master.glb")).hexdigest() == wanted_hash
            with page.expect_popup() as popup:
                page.click("#builtView")
            viewer = popup.value
            viewer.on("pageerror", lambda error: errors.append(str(error)))
            try:
                viewer.locator("#stage canvas").wait_for(timeout=15_000)
            except Exception as e:
                raise AssertionError((viewer.locator("#status").inner_text(), errors)) from e
            clips = viewer.locator("#animation option").count()
            assert clips >= 2
            assert viewer.locator("#status").inner_text().endswith("Animated 3D geometry")
            viewer.locator("#speed").select_option("2")
            viewer.locator("#loop").uncheck()
            seek = viewer.locator("#seek")
            for index in (0, clips - 1):
                viewer.locator("#animation").select_option(index=index)
                seek.press("End")
                duration = float(seek.get_attribute("max"))
                assert duration > 0 and abs(float(seek.input_value()) - duration) < 1e-12
                assert seek.get_attribute("aria-valuetext")
                assert viewer.locator("#pause").inner_text() == "Play"
                seek.evaluate("""input => {
                    input.value = Number(input.max) * 0.7;
                    input.dispatchEvent(new Event('input', {bubbles:true}));
                }""")
                viewer.locator("#pause").click()
                viewer.wait_for_function("""() => {
                    const seek = document.getElementById('seek');
                    return Math.abs(Number(seek.value)-Number(seek.max)) < 1e-12 &&
                        document.getElementById('pause').textContent === 'Play';
                }""")
            viewer.locator("#loop").check()
            seek.evaluate("""input => {
                input.value = Number(input.max) * 0.9;
                input.dispatchEvent(new Event('input', {bubbles:true}));
            }""")
            viewer.locator("#pause").click()
            viewer.wait_for_function("""() => {
                const seek = document.getElementById('seek');
                return Number(seek.value) < Number(seek.max) * 0.6;
            }""")
            assert not errors, errors
            viewer.close()
            print("PASS: browser edit, build, GLB download, WebGL and playback speed/loop/end seek")
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("--python", type=Path)
    parser.add_argument("--chromium", type=Path, help="Optional Playwright UI/WebGL smoke")
    parser.add_argument("--factory", action="store_true", help="Also exercise Launcher full export")
    args = parser.parse_args()
    app = args.app.resolve()
    executable = args.python or (app / "runtime/python.exe" if os.name == "nt" else sys.executable)
    with tempfile.TemporaryDirectory(prefix="xce-studio42-") as temp:
        work = Path(temp)
        with (work / "launcher.log").open("w+b") as log:
            process = subprocess.Popen(
                [str(executable), "-I", "-B", "-X", "utf8", str(app / "start.py")],
                stdout=subprocess.PIPE,
                stderr=log,
                cwd=work,
                env={
                    **os.environ,
                    "XCE_HOME": temp,
                    "XCE_BUSINESS_HOME": temp,
                    "XCE_NO_BROWSER": "1",
                },
            )
            address = queue.Queue()
            threading.Thread(
                target=lambda: address.put(process.stdout.readline()), daemon=True
            ).start()
            try:
                try:
                    url = address.get(timeout=25).decode().strip()
                except queue.Empty as e:
                    raise TimeoutError("Launcher did not start") from e
                assert re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/[A-Za-z0-9_-]+/", url), url
                wanted_hash = smoke(url, work, test_factory=args.factory)
                if args.chromium:
                    browser_smoke(url, args.chromium, wanted_hash)
                fetch(url, "quit", post=True)
                assert process.wait(timeout=10) == 0
            except Exception:
                log.seek(0)
                print(log.read().decode(errors="replace")[-4000:], file=sys.stderr)
                raise
            finally:
                if process.poll() is None:
                    # Factory smoke calls stop before timing out; close its parent only as fallback.
                    process.terminate()
                    process.wait(timeout=10)


if __name__ == "__main__":
    main()
