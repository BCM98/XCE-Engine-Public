"""Native Windows signature policy. Fail closed; never load code from the package."""

import ctypes
import re
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path


def standard_token() -> bool:
    """Require a non-elevated, non-administrator token before automatic setup."""
    if sys.platform != "win32":
        return False
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        adv.OpenProcessToken.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
        ]
        adv.GetTokenInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        token = wintypes.HANDLE()
        if not adv.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            return False
        try:
            # TokenElevation = 20, TOKEN_ELEVATION contains a single DWORD.
            elevated, length = wintypes.DWORD(1), wintypes.DWORD()
            ok = adv.GetTokenInformation(
                token, 20, ctypes.byref(elevated), ctypes.sizeof(elevated), ctypes.byref(length)
            )
            return bool(
                ok
                and length.value == ctypes.sizeof(elevated)
                and not elevated.value
                and not shell.IsUserAnAdmin()
            )
        finally:
            kernel.CloseHandle(token)
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
        return False


def _system():
    buffer = ctypes.create_unicode_buffer(32768)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetSystemDirectoryW.argtypes = [wintypes.LPWSTR, wintypes.UINT]
    size = kernel.GetSystemDirectoryW(buffer, len(buffer))
    if not 0 < size < len(buffer):
        raise OSError("missing Windows system directory")
    system = Path(buffer.value)
    if not system.is_absolute() or system.name.lower() != "system32":
        raise OSError("invalid system directory")
    return system


# This program is constant; no path or version is interpolated into PowerShell syntax.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$PSModuleAutoLoadingPreference = 'None'
Import-Module -Name ([System.IO.Path]::Combine($PSHOME,'Modules','Microsoft.PowerShell.Security','Microsoft.PowerShell.Security.psd1')) -ErrorAction Stop
$s = Microsoft.PowerShell.Security\Get-AuthenticodeSignature -LiteralPath $env:BCM_VERIFY_FILE
if ($s.Status -ne 'Valid' -or $s.SignatureType -ne 'Authenticode' -or $null -eq $s.SignerCertificate) { exit 10 }
$h = [System.Security.Cryptography.SHA256]::Create()
try {
  $d = [BitConverter]::ToString($h.ComputeHash($s.SignerCertificate.RawData)).Replace('-','').ToLowerInvariant()
} finally { $h.Dispose() }
if ($d -cne $env:BCM_VERIFY_PIN) { exit 11 }
if ($env:BCM_VERIFY_PRODUCT) {
  $v = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($env:BCM_VERIFY_FILE)
  if ($v.ProductName -cne $env:BCM_VERIFY_PRODUCT -or $v.ProductVersion -cne $env:BCM_VERIFY_VERSION -or
      $v.FileDescription -cne ($env:BCM_VERIFY_PRODUCT + '-AUTO-1')) { exit 12 }
}
[Console]::Out.Write('VERIFIED')
"""


def check_authenticode(path: Path, thumbprint: str, *, product=None, version=None) -> bool:
    """Verify an embedded Authenticode signature + pinned SHA-256 of the leaf DER.
    The caller must hold a read-only, no-write/no-delete file handle until CreateProcess.
    Provide product and version together to require the signed AUTO-1 resource handshake.
    """
    if (
        not standard_token()
        or not isinstance(thumbprint, str)
        or not re.fullmatch("[a-fA-F0-9]{64}", thumbprint)
    ):
        return False
    try:
        if (
            not path.is_absolute()
            or path.resolve(strict=True) != path
            or not path.is_file()
            or path.stat().st_nlink != 1
            or path.suffix.lower() != ".exe"
        ):
            return False
        system = _system()
        home = system / "WindowsPowerShell" / "v1.0"
        shell = home / "powershell.exe"
        if not shell.is_file():
            return False
        env = {
            "SystemRoot": str(system.parent),
            "WINDIR": str(system.parent),
            "PATH": str(system),
            "PSModulePath": str(home / "Modules"),
            "BCM_VERIFY_FILE": str(path),
            "BCM_VERIFY_PIN": thumbprint.lower(),
        }
        if product is not None or version is not None:
            if (
                product not in ("AST", "XCE")
                or not isinstance(version, str)
                or not re.fullmatch(r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}", version)
            ):
                return False
            env.update(BCM_VERIFY_PRODUCT=product, BCM_VERIFY_VERSION=version)
        result = subprocess.run(
            [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
            cwd=system,
            env=env,
            timeout=35,
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return result.returncode == 0 and result.stdout == b"VERIFIED"
    except (
        OSError,
        ValueError,
        AttributeError,
        RuntimeError,
        subprocess.SubprocessError,
        ctypes.ArgumentError,
    ):
        return False
