"""Open the OS default browser only after a real loopback readiness check."""

from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading


def local(url):
    # Only URLs produced by the process' own server are eligible for dispatch.
    match = re.fullmatch(r"http://127[.]0[.]0[.]1:([1-9][0-9]{0,4})(/[A-Za-z0-9_-]{43}/)", url)
    if not match or not 1024 <= int(match[1]) <= 65535:
        raise ValueError("Invalid launcher address")
    return int(match[1]), match[2]


def reachable(url):
    port, path = local(url)
    # No proxy, redirect, name resolution, external traffic, or URL in logs.
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path + "browser-ping")
        response = conn.getresponse()
        return response.status == 200 and response.read(3) == b"{}"
    except (OSError, HTTPException):
        return False
    finally:
        conn.close()


def mac_open(url):
    """Use LaunchServices directly; never place a capability in helper argv."""
    import ctypes as c

    local(url)
    cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    services = c.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
    create = cf.CFURLCreateWithBytes
    create.argtypes = [c.c_void_p, c.c_char_p, c.c_long, c.c_uint32, c.c_void_p]
    create.restype = c.c_void_p
    release = cf.CFRelease
    release.argtypes = [c.c_void_p]
    release.restype = None
    launch = services.LSOpenCFURLRef
    launch.argtypes = [c.c_void_p, c.c_void_p]
    launch.restype = c.c_int32
    encoded = url.encode("ascii")
    ref = create(None, encoded, len(encoded), 0x08000100, None)  # kCFStringEncodingUTF8
    if not ref:
        return False
    try:
        return launch(ref, None) == 0
    finally:
        release(ref)


def startup_failed():
    # Never show or copy a URL that failed its readiness check.
    message = (
        "Không khởi động được XCE. Hãy đóng rồi mở lại.\n"
        "XCE could not start. Close and reopen it.\n无法启动 XCE，请重新打开。"
    )
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "XCE", 0x10010)
    elif sys.platform == "darwin":
        subprocess.run(
            ["/usr/bin/osascript", "-e", 'display alert "' + message + '"'],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            shell=False,
        )
    elif sys.stderr:
        print(message, file=sys.stderr)


def open_default(url):
    local(url)
    if sys.platform == "win32":
        os.startfile(url, "open")
        return True
    if sys.platform == "darwin":
        return mac_open(url)
    # Linux source checkouts only. xdg-open receives the address as argv.
    opener = "/usr/bin/xdg-open"
    env = os.environ.copy()
    env.pop("BROWSER", None)
    # One native handoff, no shell or fallback browser command.
    return (
        subprocess.run(
            [opener, url],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
            shell=False,
        ).returncode
        == 0
    )


def offer_copy(url):
    """Manual recovery. Never put the private session URL on the clipboard unasked."""
    local(url)
    question = (
        "XCE chưa nhận được phản hồi từ trình duyệt. Sao chép liên kết riêng để mở thủ công? "
        "Chỉ dán vào thanh địa chỉ, không chia sẻ.\n\n"
        "No browser response. Copy the private link to open manually? Do not share it.\n\n"
        "浏览器未响应。复制私密链接以手动打开吗？请勿分享。"
    )
    if sys.platform == "win32":
        import ctypes

        # MB_YESNO, default No, foreground. No URL in a command line.
        if ctypes.windll.user32.MessageBoxW(None, question, "XCE", 0x10124) != 6:
            return
        system = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetSystemDirectoryW(system, len(system))
        if not 0 < n < len(system):
            return
        command = str(Path(system.value) / "clip.exe")
        data = url.encode("utf-16-le")
    elif sys.platform == "darwin":
        # Static prompt only; never interpolate the link into AppleScript.
        script = (
            'display dialog "' + question + '" buttons {"Cancel", "Copy link"} '
            'default button "Cancel" cancel button "Cancel" with title "XCE"'
        )
        answer = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            shell=False,
        )
        if answer.returncode:
            return
        command, data = "/usr/bin/pbcopy", url.encode("ascii")
    else:
        if sys.stderr and sys.stderr.isatty():
            print("XCE: open this private link locally; do not share it:", url, file=sys.stderr)
        return
    subprocess.run(
        [command],
        input=data,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=True,
        shell=False,
    )


def browser_family(agent):
    for marker, family in (
        ("Edg/", "Edge"),
        ("Firefox/", "Firefox"),
        ("Chrome/", "Chrome"),
        ("Safari/", "Safari"),
    ):
        if marker in agent:
            return family
    return "Other"


def trial_record():
    # Optional isolated QA only. Never store the capability, address, headers,
    # title, account, timestamp or a caller-selected path.
    nonce = os.environ.pop("XCE_BROWSER_QA", "")
    if not re.fullmatch("[0-9a-f]{32}", nonce):
        return None
    path = Path.home() / (".xce-browser-" + nonce + ".json")
    try:
        return os.fdopen(
            os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8"
        )
    except OSError:
        return None


class BrowserLaunch:
    def __init__(self, url):
        local(url)
        self.url = url
        self.done = threading.Event()
        self.failed = threading.Event()
        self.started = False
        self.document_seen = False
        self.lock = threading.Lock()
        self.record = None

    def _note(self, event, agent="", **fields):
        with self.lock:
            if self.record:
                row = dict(event=event, pid=os.getpid(), family=browser_family(agent), **fields)
                try:
                    print(json.dumps(row), file=self.record, flush=True)
                except OSError:
                    pass

    def start(self):
        if self.started:
            return
        self.started = True
        if os.environ.get("XCE_NO_BROWSER"):
            # The explicit CLI/headless contract is the only stdout URL.
            if sys.stdout:
                print(self.url, flush=True)
            return
        self.record = trial_record()
        threading.Thread(target=self._open, daemon=True, name="XCE-browser").start()

    def _open(self):
        if not reachable(self.url):
            if not self.done.is_set():
                try:
                    startup_failed()
                finally:
                    self.failed.set()
            return
        if self.done.is_set():
            return
        self._note("dispatch")
        try:
            accepted = open_default(self.url)
        except (OSError, AttributeError, subprocess.SubprocessError):
            accepted = False
        # Success from an OS association is not proof the page has loaded.
        if self.done.wait(20 if accepted else 1):
            return
        self._note("fallback")
        try:
            offer_copy(self.url)
        except (OSError, subprocess.SubprocessError):
            if sys.stderr:
                print("XCE: unable to copy. Check your default browser.", file=sys.stderr)

    def document(self, agent):
        if not self.document_seen:
            self.document_seen = True
            self._note("document", agent)

    def ready(self, payload, agent):
        if (
            not self.document_seen
            or not isinstance(payload, dict)
            or set(payload) != {"titleOK", "visible", "webdriver"}
            or any(type(v) is not bool for v in payload.values())
            or not payload["titleOK"]
        ):
            raise ValueError("Invalid launcher acknowledgement")
        if payload["visible"] and not self.done.is_set():
            self.done.set()
            self._note("ready", agent, **payload)

    def close(self):
        self.done.set()
        with self.lock:
            if self.record:
                self.record.close()
                self.record = None
