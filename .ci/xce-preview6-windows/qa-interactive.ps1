[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$CandidateDir,
  [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{40}$')][string]$Commit,
  [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$InstallerSHA256,
  [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$ManifestSHA256,
  [Parameter(Mandatory=$true)][ValidateRange(100000,536870912)][long]$InstallerBytes,
  [Parameter(Mandatory=$true)][string]$Python,
  [switch]$ConfirmDisposableDesktop,
  [switch]$AutomateIsolatedConsent
)
$ErrorActionPreference = 'Stop'
if (!$ConfirmDisposableDesktop -or !$IsWindows -or ![Environment]::Is64BitOperatingSystem) {
    throw 'BLOCKED: requires explicit disposable Windows x64 interactive test desktop'
}
$me = [Security.Principal.WindowsIdentity]::GetCurrent()
if ([Security.Principal.WindowsPrincipal]::new($me).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'BLOCKED: the installer must be tested by an actual standard user'
}
$sid = (Get-Process -Id $PID).SessionId
if (![Environment]::UserInteractive -or $sid -le 0 -or
    @((Get-Process explorer -ErrorAction SilentlyContinue) | Where-Object SessionId -eq $sid).Count -ne 1) {
    throw 'BLOCKED: no owned Explorer desktop in the current test session. Do not fabricate one.'
}
$slot = Join-Path $env:LOCALAPPDATA 'XCE-Public-4.3-p6'
$reg = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\XCE-Public-4.3-p6'
$menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'XCE Public 4.3.0-preview.6.lnk'
$desktop = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'XCE Public 4.3.0-preview.6.lnk'
foreach ($name in @($slot,$reg,$menu,$desktop)) {
    if (Test-Path -LiteralPath $name) { throw 'BLOCKED: fixture is not a clean test profile' }
}
$env:SOURCE_SHA = $Commit
$env:EXPECTED_SHA = $InstallerSHA256
$env:EXPECTED_MANIFEST = $ManifestSHA256
$env:EXPECTED_BYTES = [string]$InstallerBytes
& (Join-Path $PSScriptRoot 'verify.ps1') -CandidateDir $CandidateDir -VerifyOnly
$Python = (Resolve-Path -LiteralPath $Python).Path
$pyDir = Split-Path -LiteralPath $Python -Parent
$allowed = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'),
    (Join-Path $env:ProgramW6432 'Python312\python.exe')
)
if ($Python -notin $allowed) { throw 'BLOCKED: use separately installed official CPython in standard path' }
foreach ($file in @($Python,(Join-Path $pyDir 'python312.dll'))) {
    $sign = Get-AuthenticodeSignature -LiteralPath $file
    if ($sign.Status -ne 'Valid' -or $sign.SignatureType -ne 'Authenticode' -or
        $sign.SignerCertificate.GetNameInfo('SimpleName',$false) -cne 'Python Software Foundation') {
        throw 'BLOCKED: official Python signature did not verify'
    }
}
& $Python -I -S -B -c "import sys,sysconfig;assert sys.implementation.name=='cpython' and (3,12,10)<=sys.version_info[:3]<(3,13) and sys.version_info.releaselevel=='final' and sysconfig.get_platform()=='win-amd64'"
if ($LASTEXITCODE) { throw 'BLOCKED: external CPython wrong ABI' }
function Wait-Exit($process, $seconds, $label) {
    if (!$process.WaitForExit(1000 * $seconds)) { throw "BLOCKED: $label timed out; no retry" }
    if ($process.ExitCode -ne 0) { throw "FAIL: $label exit $($process.ExitCode); no retry" }
}
function Normalize-Name([string]$name) {
    return (($name -creplace '&','').Trim())
}
# UI Automation is limited to owned top-level/descendant controls of the candidate process.
# A SmartScreen/default browser prompt or unknown language cannot match these approved controls.
function Wait-Control($process, $controlType, [string]$pattern, [int]$seconds) {
    $end = [DateTime]::UtcNow.AddSeconds($seconds)
    $children = [Windows.Automation.TreeScope]::Children
    $desc = [Windows.Automation.TreeScope]::Descendants
    $all = [Windows.Automation.Condition]::TrueCondition
    do {
        if ($process.HasExited) { throw 'Candidate ended before the expected installer page' }
        $matches = @()
        foreach ($top in [Windows.Automation.AutomationElement]::RootElement.FindAll($children,$all)) {
            try {
                if ($top.Current.ProcessId -ne $process.Id -or $top.Current.IsOffscreen -or
                    (Normalize-Name $top.Current.Name) -cne 'XCE Public 4.3.0-preview.6 Setup') { continue }
                foreach ($e in $top.FindAll($desc,$all)) {
                    try {
                        if ($e.Current.ProcessId -eq $process.Id -and $e.Current.ControlType -eq $controlType -and
                            $e.Current.IsEnabled -and !$e.Current.IsOffscreen -and
                            (Normalize-Name $e.Current.Name) -cmatch $pattern) { $matches += $e }
                    } catch [Windows.Automation.ElementNotAvailableException] { }
                }
            } catch [Windows.Automation.ElementNotAvailableException] { }
        }
        if ($matches.Count -eq 1) { return $matches[0] }
        if ($matches.Count -gt 1) { throw 'BLOCKED: multiple candidate controls; hand review only' }
        Start-Sleep -Milliseconds 300
    } while ([DateTime]::UtcNow -lt $end)
    throw 'BLOCKED: expected owned installer control unavailable; no fallback or simulated keys'
}
function Invoke-InstallerButton($process, [string]$name, [int]$seconds) {
    $e = Wait-Control $process ([Windows.Automation.ControlType]::Button) $name $seconds
    $e.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
}
$beforePath = @([Environment]::GetEnvironmentVariable('Path','User'), [Environment]::GetEnvironmentVariable('Path','Machine'))
$exe = Join-Path $CandidateDir 'XCE-4.3.0-preview.6-Windows-x64-Unsigned-Setup.exe'
if ($AutomateIsolatedConsent) {
    Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
    Write-Host 'Use only this authorized disposable QA desktop. Verify the language dialog, select English; cancel if Windows warns or blocks.'
} else {
    Write-Host 'Manual: select language, review the exact 6-Core PyPI consent page, accept only this fixture, then finish. Keep OS protections unchanged; cancel if blocked.'
}
$setup = Start-Process -FilePath $exe -PassThru
if ($AutomateIsolatedConsent) {
    Invoke-InstallerButton $setup '^Next( ?[>])?$' 60
    $check = Wait-Control $setup ([Windows.Automation.ControlType]::CheckBox) '^I accept the terms of the License Agreement$' 15
    if ($check.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Current.ToggleState -ne
        [Windows.Automation.ToggleState]::Off) { throw 'BLOCKED: consent checkbox is not initially off' }
    $check.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Toggle()
    Invoke-InstallerButton $setup '^Install$' 12
    Invoke-InstallerButton $setup '^Finish$' 335
}
Wait-Exit $setup 420 'interactive consent/install'
$app = Join-Path $slot 'app'
$manifest = Join-Path $app 'manifest.json'
if ((Get-FileHash -LiteralPath $manifest -Algorithm SHA256).Hash -ine $ManifestSHA256) { throw 'FAIL installed manifest pin' }
$inspect = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
if ($inspect.commit -cne $Commit -or $inspect.target -cne 'Windows-x64' -or $inspect.version -cne '4.3.0-preview.6') {
    throw 'FAIL installed source/target/version'
}
& $Python -I -S -B -X utf8 (Join-Path $app 'manage.py') verify $app --pin $ManifestSHA256
if ($LASTEXITCODE) { throw 'FAIL installed complete payload verification' }
if (!(Test-Path -LiteralPath $menu) -or !(Test-Path -LiteralPath $desktop) -or
    (Get-ItemProperty -LiteralPath $reg).DisplayVersion -cne '4.3.0-preview.6') {
    throw 'FAIL expected native shortcut or uninstall registration'
}
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($menu)
if ($shortcut.TargetPath -ine $Python -or $shortcut.Arguments -cne ('-I -S -B -X utf8 "' + (Join-Path $app 'start.py') + '" launcher')) {
    throw 'FAIL absolute checked shortcut interpreter and args mismatch'
}
$nonce = [Guid]::NewGuid().ToString('N')
$qaFile = Join-Path $HOME ('.xce-browser-' + $nonce + '.json')
Remove-Item Env:XCE_NO_BROWSER -ErrorAction SilentlyContinue
$env:XCE_BROWSER_QA = $nonce
$browserReady = $false
try {
    Write-Host 'Opening installed Start Menu shortcut exactly once, using OS default browser. Do not paste or navigate to a private address.'
    Start-Process -FilePath $menu
    $until = [DateTime]::UtcNow.AddSeconds(35)
    do {
        if (Test-Path -LiteralPath $qaFile) {
            try {
                $events = @(Get-Content -LiteralPath $qaFile | ForEach-Object { $_ | ConvertFrom-Json })
                $tags = @($events.event) -join ','
                $families = @('Edge','Chrome','Firefox','Safari','Chromium','Opera')
                if ($tags -ceq 'dispatch,document,ready' -and
                    @($events.pid | Select-Object -Unique).Count -eq 1 -and
                    (Get-Process -Id $events[-1].pid -ErrorAction Stop).SessionId -eq $sid -and
                    $events[-1].family -in $families -and $events[-1].family -ceq $events[-2].family -and
                    $events[-1].visible -eq $true -and $events[-1].titleOK -eq $true -and
                    $events[-1].webdriver -eq $false) { $browserReady = $true; break }
            } catch { }
        }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $until)
} finally {
    Remove-Item Env:XCE_BROWSER_QA -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $qaFile) { Remove-Item -LiteralPath $qaFile -Force }
}
if ($browserReady) {
    $confirm = Read-Host 'Confirm the XCE Launcher was visibly open in your default browser after that one shortcut launch (y/N)'
    $browserReady = $confirm -ceq 'y'
}
if (!$browserReady) { Write-Warning 'GUI BLOCKED or FAIL: visible non-WebDriver same-process receipt and observer did not both verify. No second launch.' }
[void](Read-Host 'Close XCE through Quit if open. Press Enter to begin uninstall')
$un = Start-Process -FilePath (Join-Path $slot 'Uninstall.exe') -ArgumentList '/S' -PassThru
Wait-Exit $un 55 'native uninstall'
foreach ($path in @($slot,$menu,$desktop,$reg)) {
    if (Test-Path -LiteralPath $path) { throw 'FAIL uninstall cleanup' }
}
$afterPath = @([Environment]::GetEnvironmentVariable('Path','User'), [Environment]::GetEnvironmentVariable('Path','Machine'))
if ($beforePath[0] -cne $afterPath[0] -or $beforePath[1] -cne $afterPath[1] -or !(Test-Path -LiteralPath $Python)) {
    throw 'FAIL separate Python or PATH changed'
}
Write-Host 'PASS native consent install, all payload hashes, registered shortcuts, verify and uninstall on one standard user.'
if (!$browserReady) { throw 'Native GUI BLOCKED/FAIL: do not promote the candidate' }
Write-Host 'PASS native GUI: installed shortcut only, ready JS receipt, visible observer confirmation.'

