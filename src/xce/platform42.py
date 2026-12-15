"""Host probes and process boundaries shared by the launcher and local production."""

import json
import os
import platform
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any


def target(system=None, machine=None):
    osname = system or platform.system()
    cpu = (machine or platform.machine()).lower()
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(cpu)
    if (
        osname not in {"Windows", "Linux", "Darwin"}
        or not arch
        or (arch != "x64" and osname != "Darwin")
    ):
        raise ValueError("unsupported architecture")
    return ("macOS" if osname == "Darwin" else osname) + "-" + arch


def spawn_options() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": 0x200}  # CREATE_NEW_PROCESS_GROUP
    return {"start_new_session": True}


def stop_tree(proc: subprocess.Popen):
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            taskkill = Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"
            done = subprocess.run(
                [taskkill, "/PID", str(proc.pid), "/T", "/F"],
                timeout=12,
                check=False,
                capture_output=True,
            )
            if done.returncode and proc.poll() is None:
                raise OSError("task tree cancellation failed")
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)


def peak_kib():
    if os.name == "nt":
        return None
    import resource

    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value // 1024 if sys.platform == "darwin" else value


def host_memory():
    if os.name == "nt":
        import ctypes

        status = (ctypes.c_ulonglong * 8)()
        status[0] = ctypes.sizeof(status)
        if vars(ctypes)["windll"].kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status[1], status[2]
    if sys.platform == "darwin":
        try:
            total = int(
                subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"], timeout=5)
            )
            lines = subprocess.check_output(["/usr/bin/vm_stat"], text=True, timeout=5).splitlines()
            free = sum(
                int(line.split(":")[1].strip(" ."))
                for line in lines
                if line.startswith(("Pages free:", "Pages inactive:"))
            )
            return total, free * int(lines[0].split("page size of ")[1].split()[0])
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            pass
    return None, None


def executable(name):
    override = os.getenv("XCE_" + name.upper() + "_PATH")
    if override:
        path = Path(override)
        if not path.is_absolute() or not path.is_file():
            raise ValueError("invalid executable path")
        return str(path)
    return shutil.which(name)


def device_details():
    result: dict[str, Any] = {
        "cpu": platform.processor() or platform.machine(),
        "threads": os.cpu_count(),
        "cores": None,
        "gpu": [],
        "backend": "CPU",
        "accelerated": None,
    }
    try:
        if os.name == "nt":
            ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            query = """[Console]::OutputEncoding=[Text.Encoding]::UTF8; $c=Get-CimInstance Win32_Processor; @{cpu=($c.Name -join ', '); cores=($c.NumberOfCores|Measure-Object -Sum).Sum;gpu=@(Get-CimInstance Win32_VideoController|Select-Object Name,DriverVersion,AdapterRAM)}|ConvertTo-Json -Compress"""
            result.update(
                json.loads(
                    subprocess.check_output(
                        [ps, "-NoProfile", "-NonInteractive", "-Command", query], timeout=12
                    )
                )
            )
        elif sys.platform == "darwin":
            result["cores"] = int(
                subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.physicalcpu"], timeout=5)
            )
            result["gpu"] = json.loads(
                subprocess.check_output(
                    ["/usr/sbin/system_profiler", "SPDisplaysDataType", "-json"], timeout=15
                )
            )["SPDisplaysDataType"]
        else:
            info = Path("/proc/cpuinfo").read_text().split("\n\n")
            rows = [
                dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
                for block in info
            ]
            fields = [{k.strip(): v.strip() for k, v in r.items()} for r in rows if r]
            result["cpu"] = fields[0].get("model name", result["cpu"])
            result["cores"] = (
                len({(r.get("physical id"), r["core id"]) for r in fields if "core id" in r})
                or None
            )
            for card in Path("/sys/class/drm").glob("card[0-9]*/device"):
                if (card / "uevent").exists():
                    result["gpu"].append(
                        dict(
                            s.split("=", 1)
                            for s in (card / "uevent").read_text().splitlines()
                            if s.startswith(("DRIVER=", "PCI_ID="))
                        )
                    )
        if shutil.which("nvidia-smi"):
            gpu_rows = subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.total,driver_version",
                    "--format=csv,noheader,nounits",
                ],
                text=True,
                timeout=6,
            )
            result["nvidia"] = [
                {"name": n, "vram_mib": int(m), "driver": v}
                for n, m, v in (line.split(", ") for line in gpu_rows.splitlines())
            ]
    except (OSError, ValueError, IndexError, KeyError, subprocess.SubprocessError):
        result["probe_partial"] = True
    result["tools"] = {name: bool(executable(name)) for name in ("godot", "blender", "node")}
    try:
        from importlib import import_module

        ctx = graphics_context(import_module("moderngl"))
        try:
            renderer = ctx.info["GL_RENDERER"]
            result["renderer"] = renderer
            result["backend"] = "OpenGL " + str(ctx.info["GL_VERSION"])
            result["accelerated"] = (
                False
                if any(
                    x in renderer.lower()
                    for x in ("llvmpipe", "softpipe", "swiftshader", "software")
                )
                else None
            )
        finally:
            ctx.release()
    except Exception as exc:  # noqa: BLE001 - optional glcontext drivers raise plain Exception
        result["graphics_error"] = type(exc).__name__
        result["graphics_status"] = "OpenGL unavailable or not installed"
    return result


def graphics_context(gl):
    if sys.platform != "linux":
        return gl.create_standalone_context(require=330)
    try:
        return gl.create_standalone_context(require=330, backend="egl")
    except Exception:
        if os.environ.get("LIBGL_ALWAYS_SOFTWARE") == "1":
            raise
        print("EGL unavailable, retrying with Mesa software rendering", file=sys.stderr)
        os.environ["LIBGL_ALWAYS_SOFTWARE"] = "1"
        return gl.create_standalone_context(require=330, backend="egl")


def policy(name):
    profiles = {"AUTO": 512, "XCE_RTX3050_4GB_OPTIMIZED": 256}
    if name not in profiles:
        raise ValueError("unknown scheduling profile")
    return {
        "profile": name,
        "tile": profiles[name],
        "workers": 1,
        "gpu_jobs": 1,
        "batch": 1,
        "master_resample": False,
        "texture_streaming": "one character",
        "cache": "content-addressed",
    }
