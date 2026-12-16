#requires -Version 7.2
<#
Native Windows auto-open evidence for AST and XCE. For an explicitly authorized
disposable QA account ALREADY logged in, with an unlocked user-owned Explorer
desktop. Use pwsh -STA. Run only after the exact reviewed installer asset and
its complete installed inventory passed the lifecycle gate. No Browser/Windows
policy changes, credentials, remote access, headless, direct URI navigation,
or artificial default association. The sole launch action is Shell open on
the actual installed .lnk. Use -RequirePass when a CI test must fail closed.
Output is one compact JSON object (fixed enums, counts and booleans only).
#>
[CmdletBinding()]
param(
 [Parameter(Mandatory)][ValidateSet('AST','XCE')][string] $Tool,
 [Parameter(Mandatory)][ValidateSet('Programs','Desktop')][string] $Shortcut,
 [Parameter(Mandatory)][ValidateSet('ColdWindow','WarmWindow')][string] $Phase,
 [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string] $ExecutableSHA256,
 [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string] $EntrySHA256,
 [switch] $RequirePass,
 [ValidatePattern('^[Ss]-1-5-21-[0-9]+-[0-9]+-[0-9]+-[0-9]+$')][string] $DisposableUserSID,
 [switch] $AllowNonInteractiveProof
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$script:LaunchAttempts=0
$script:ShellStartupProof='NOT_RUN'

function Need([bool] $Condition, [string] $Reason) {
    if (-not $Condition) { throw [InvalidOperationException]::new($Reason) }
}
function NormalRoot([string] $Path) {
    $item = Get-Item -LiteralPath $Path -Force
    Need ($item -is [IO.DirectoryInfo]) 'NotDirectory'
    $full = $item.FullName
    while ($null -ne $item) {
        Need ($item -is [IO.DirectoryInfo] -and -not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'LinkedFolder'
        $item = $item.Parent
    }
    return $full
}
function PlainFile([string] $Path) {
    $file = Get-Item -LiteralPath $Path -Force
    Need ($file -is [IO.FileInfo] -and -not ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'LinkedOrInvalidFile'
    $null = NormalRoot $file.DirectoryName
    return $file
}
function CheckSHA([string] $Path, [string] $Digest) {
    $f = PlainFile $Path
    Need ((Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash -ieq $Digest) 'InstalledPinMismatch'
}
function Emit([string] $Outcome,[string] $Reason,[string] $Family='Unverified',[bool] $Visible=$false,[bool] $Ready=$false,[bool] $Dispatched=$false) {
    $r = [ordered]@{
        tool=$Tool; shortcut=$Shortcut; phase=$Phase; outcome=$Outcome; reason=$Reason
        browserFamily=$Family; browserDispatched=$Dispatched; visibleTitleObserved=$Visible; browserReady=$Ready
        launchAttempts=$script:LaunchAttempts; shellStartupProof=$script:ShellStartupProof
    }
    [Console]::WriteLine(($r | ConvertTo-Json -Compress))
    if ($RequirePass -and $Outcome -ne 'PASS') { exit 1 }
    exit 0
}
function ReceiptState([string] $Content, [string] $ToolName, [string] $DefaultFamily) {
    $state = [ordered]@{declared=$false; accepted=$false; document=$false; ready=$false; fallback=$false; sender=0; rejected=$false}
    # Ignore only an incomplete final line from a concurrently appending writer.
    $end = $Content.LastIndexOf([char]10)
    if ($end -lt 0) { return $state }
    $lines = $Content.Substring(0,$end).Split([char]10)
    if ($lines.Count -gt 16) { $state.rejected=$true; return $state }
    foreach ($line in $lines) {
        try { $x = $line | ConvertFrom-Json -AsHashtable -Depth 2 } catch { $state.rejected=$true; return $state }
        if ($null -eq $x -or $x -isnot [Collections.IDictionary] -or
            $x['event'] -cnotin @('dispatch','document','ready','fallback') -or
            $x['pid'] -isnot [ValueType] -or $x['pid'] -is [bool] -or
            $x['pid'] -ne [math]::truncate($x['pid']) -or $x['pid'] -lt 1 -or $x['pid'] -gt [int]::MaxValue) {
            $state.rejected=$true; return $state
        }
        $event = $x['event']
        $allowed = @('event','pid','family')
        if ($event -ceq 'dispatch') { $allowed += 'accepted' }
        if ($event -ceq 'ready') {
            if ($ToolName -ceq 'AST') { $allowed += @('title_matches','visible','interactive') }
            else { $allowed += @('titleOK','visible','webdriver') }
        }
        if (@($x.Keys | Where-Object { $_ -cnotin $allowed }).Count -gt 0) {
            $state.rejected=$true;return $state
        }
        if ($state.sender -eq 0) { $state.sender=[int]$x['pid'] }
        if ($state.sender -ne $x['pid']) { $state.rejected=$true;return $state }
        if ($event -ceq 'fallback') { $state.fallback=$true }
        elseif ($event -ceq 'dispatch') {
            if ($state.declared) { $state.rejected=$true;return $state }
            $state.declared=$true
            if ($x.Contains('accepted')) { $state.accepted=$x['accepted'] -is [bool] -and $x['accepted'] }
            else { $state.accepted=$ToolName -ceq 'XCE' }
        } elseif ($event -ceq 'document' -and $x['family'] -ceq $DefaultFamily) {
            $state.document=$true
        } elseif ($event -ceq 'ready' -and $state.document -and $x['family'] -ceq $DefaultFamily) {
            if ($ToolName -ceq 'AST') {
                $state.ready=$x['title_matches'] -is [bool] -and $x['title_matches'] -and
                    $x['visible'] -is [bool] -and $x['visible'] -and
                    $x['interactive'] -is [bool] -and $x['interactive']
            } else {
                $state.ready=$x['titleOK'] -is [bool] -and $x['titleOK'] -and
                    $x['visible'] -is [bool] -and $x['visible'] -and
                    $x['webdriver'] -is [bool] -and -not $x['webdriver']
            }
        }
    }
    return $state
}
function Read-Receipt([string] $Path) {
    $file = PlainFile $Path
    Need ($file.Length -le 4096) 'ReceiptTooLarge'
    $share = [IO.FileShare]'ReadWrite, Delete'
    $src = [IO.File]::Open($file.FullName,[IO.FileMode]::Open,[IO.FileAccess]::Read,$share)
    try {
        $raw=[byte[]]::new(4097); $n=0
        while ($n -lt $raw.Length) {
            $got=$src.Read($raw,$n,$raw.Length-$n)
            if ($got -eq 0) { break }
            $n += $got
        }
        Need ($n -le 4096) 'ReceiptTooLarge'
        return [Text.UTF8Encoding]::new($false,$true).GetString($raw,0,$n)
    } finally { $src.Dispose() }
}

if (-not $IsWindows -or -not [Environment]::Is64BitProcess -or
    [Threading.Thread]::CurrentThread.GetApartmentState() -ne [Threading.ApartmentState]::STA) {
    Emit 'NOT_RUN' 'RequiresWindowsX64Sta'
}
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if ($identity.User.Value -in @('S-1-5-18','S-1-5-19','S-1-5-20') -or
    'S-1-5-32-544' -in @($identity.Groups | ForEach-Object Value) -or
    ([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Emit 'NOT_RUN' 'RequiresStandardUser'
}
$sid = $identity.User.Value
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId
try {
    $nativeSource = Join-Path $PSScriptRoot 'DesktopEvidence.cs'
    CheckSHA $nativeSource '56f36e0cd8585b3f679b14e0f8ed0ac04890930208616446b81379496e1a08e2'
    Add-Type -Path $nativeSource
    $desktop = [BcmBrowserQa.Native]::Interactive($session,$sid,(Join-Path $env:SystemRoot 'explorer.exe'))
} catch { Emit 'NOT_RUN' 'DesktopProbeUnavailable' }
$gui = $desktop -ceq 'ActiveOwnedExplorerDesktop'
if (-not $gui) {
    if (-not $AllowNonInteractiveProof -or $Tool -cne 'XCE' -or $DisposableUserSID -cne $sid -or
        $desktop -cnotin @('NoOwnedExplorerDesktop','NotInteractiveProcess','SessionNotActive')) {
        Emit 'NOT_RUN' $desktop
    }
}

if ($Tool -ceq 'AST') {
    if ($Shortcut -cne 'Programs') { Emit 'NOT_RUN' 'AstDesktopShortcutNotProvided' }
    $slot='AST-Preview-1.2'; $linkName='AST 1.2 Preview.lnk'
    $targetRelative='runtime\pythonw.exe'; $entryRelative='app\launcher.py'
    $tail=@('ui','--open-browser'); $title='AST Public'
    $qaVar='AST_BROWSER_QA'; $noBrowserVar='AST_NO_BROWSER'
} else {
    $slot='XCE-Public-4.3-p4\app'; $linkName='XCE Public 4.3.0-preview.4.lnk'
    $targetRelative='runtime\python.exe'; $entryRelative='start.py'
    $tail=@('launcher'); $title='XCE · 4.3 Character Preview'
    $qaVar='XCE_BROWSER_QA'; $noBrowserVar='XCE_NO_BROWSER'
}
if ([Environment]::GetEnvironmentVariable($noBrowserVar,'Process') -or
    [Environment]::GetEnvironmentVariable($qaVar,'Process')) { Emit 'NOT_RUN' 'ExistingBrowserOverride' }
$family='Unverified'
if ($gui) {
try {
    $browser = [BcmBrowserQa.Native]::ProtocolHandler()
    if (-not $browser -or -not [IO.Path]::IsPathFullyQualified($browser)) { Emit 'NOT_RUN' 'HttpAssociationUnavailable' }
    $browser = (PlainFile $browser).FullName
    $family = switch ([IO.Path]::GetFileName($browser).ToLowerInvariant()) {
        'msedge.exe' { 'Edge' }
        'chrome.exe' { 'Chrome' }
        'firefox.exe' { 'Firefox' }
        default { 'Unverified' }
    }
    if ($family -ceq 'Unverified') { Emit 'NOT_RUN' 'DefaultHandlerNotEdgeChromeFirefox' }
} catch { Emit 'NOT_RUN' 'DefaultHandlerUnavailable' }

$before = [BcmBrowserQa.Native]::Probe($browser,$sid,$session,$title)
if ($before.ExpectedVisibleTitles -gt 0) { Emit 'NOT_RUN' 'StaleProductWindow' $family }
if (($Phase -ceq 'ColdWindow' -and $before.VisibleWindows -gt 0) -or
    ($Phase -ceq 'WarmWindow' -and $before.VisibleWindows -lt 1)) { Emit 'NOT_RUN' 'BrowserWindowPreconditionNotMet' $family }
}

try {
    $userHome = NormalRoot ([Environment]::GetFolderPath('UserProfile'))
    $local = NormalRoot ([Environment]::GetFolderPath('LocalApplicationData'))
    Need ($local.StartsWith(($userHome+'\'),[StringComparison]::OrdinalIgnoreCase)) 'WrongUserAppRoot'
    $app = NormalRoot (Join-Path $local $slot)
    $exe = Join-Path $app $targetRelative
    $entry = Join-Path $app $entryRelative
    CheckSHA $exe $ExecutableSHA256
    CheckSHA $entry $EntrySHA256
    $kind = if ($Shortcut -ceq 'Programs') { 'Programs' } else { 'DesktopDirectory' }
    $links = NormalRoot ([Environment]::GetFolderPath($kind))
    Need ($links.StartsWith(($userHome+'\'),[StringComparison]::OrdinalIgnoreCase)) 'WrongUserShortcutFolder'
    $link = (PlainFile (Join-Path $links $linkName)).FullName
    $shell = New-Object -ComObject WScript.Shell
    $candidate = $shell.CreateShortcut($link)
    Need ($candidate.TargetPath -ieq $exe) 'ShortcutTargetMismatch'
    $actual = [BcmBrowserQa.Native]::Args($candidate.Arguments)
    $wanted = @('-I','-B','-X','utf8',$entry)+$tail
    Need ($actual.Length -eq $wanted.Count) 'ShortcutArgumentCountMismatch'
    for ($index=0; $index -lt $actual.Length; $index++) {
        if ($index -eq 4) { Need ($actual[$index] -ieq $wanted[$index]) 'ShortcutEntryMismatch' }
        else { Need ($actual[$index] -ceq $wanted[$index]) 'ShortcutArgumentsMismatch' }
    }
    $nonce = [guid]::NewGuid().ToString('N')
    $record = Join-Path $userHome ('.'+$Tool.ToLowerInvariant()+'-browser-'+$nonce+'.json')
    Need (-not (Test-Path -LiteralPath $record)) 'ReceiptAlreadyExists'
} catch { Emit 'FAIL' 'InstalledShortcutOrEntryProofFailed' $family }

if (-not $gui) {
    # Noninteractive startup proof only, never a browser pass. Do not set
    # XCE_NO_BROWSER: its documented CLI mode writes the private URI to stdout.
    # A second Shell launch is forbidden regardless of whether this one succeeds.
    $script:ShellStartupProof='NOT_VERIFIED'
    $procName=[IO.Path]::GetFileNameWithoutExtension($exe)
    $existing=@(Get-Process -Name $procName -ErrorAction SilentlyContinue | Where-Object {
        [BcmBrowserQa.Native]::OwnedImage($_.Id,$session,$exe,$sid)
    })
    if ($existing.Count -gt 0) { Emit 'NOT_RUN' 'PreviousPackagedLauncher' }
    $clock=[Diagnostics.Stopwatch]::StartNew()
    try {
        $start=[Diagnostics.ProcessStartInfo]::new()
        $start.FileName=$link; $start.Verb='open'; $start.UseShellExecute=$true
        $start.WorkingDirectory=$links
        $script:LaunchAttempts=1
        $child=[Diagnostics.Process]::Start($start)
        if ($null -ne $child) { $child.Dispose() }
        while ($clock.Elapsed.TotalSeconds -lt 12) {
            foreach ($p in @(Get-Process -Name $procName -ErrorAction SilentlyContinue)) {
                if (-not [BcmBrowserQa.Native]::OwnedImage($p.Id,$session,$exe,$sid)) { continue }
                $active=Get-CimInstance -ClassName Win32_Process -Filter ('ProcessId = '+$p.Id)
                if ($null -eq $active -or -not $active.CommandLine) { continue }
                # CommandLine is only examined in memory for this already identity-checked
                # executable; never print, persist or echo any process command line.
                $observed=[BcmBrowserQa.Native]::Args($active.CommandLine)
                if ($observed.Length -ne ($wanted.Count+1) -or $observed[0] -ine $exe) { continue }
                $same=$true
                for ($k=0; $k -lt $wanted.Count; $k++) {
                    if (($k -eq 4 -and $observed[$k+1] -ine $wanted[$k]) -or
                        ($k -ne 4 -and $observed[$k+1] -cne $wanted[$k])) { $same=$false; break }
                }
                if ($same -and [BcmBrowserQa.Native]::OwnedImage($p.Id,$session,$exe,$sid)) {
                    $script:ShellStartupProof='PASS'
                    Emit 'NOT_RUN' $desktop
                }
            }
            Start-Sleep -Milliseconds 150
        }
    } catch { Emit 'NOT_RUN' 'NoninteractiveShellProofUnavailable' }
    Emit 'NOT_RUN' $desktop
}

# Do not adjust UserChoice, start a browser directly or pass a URL. Set only the
# current process's temporary observer nonce; Explorer handoff may drop it.
$started=$false
$watch = [Diagnostics.Stopwatch]::StartNew()
try {
    [Environment]::SetEnvironmentVariable($qaVar,$nonce,'Process')
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName=$link; $start.Verb='open'; $start.UseShellExecute=$true
    $start.WorkingDirectory=$links
    $script:LaunchAttempts=1
    $child = [Diagnostics.Process]::Start($start)
    if ($null -ne $child) { $child.Dispose() }
    $started=$true
} catch { $started=$false }
finally { [Environment]::SetEnvironmentVariable($qaVar,$null,'Process') }

if (-not $started) { Emit 'NOT_VERIFIED' 'ShellOpenDidNotConfirm' $family }
$provenVisible=$false
$provenReady=$false
$accepted=$false
$sawDocument=$false
$desktopStayedActive=$true
$matchingReadyAndVisible=$false
try {
    while ($watch.Elapsed.TotalSeconds -lt 50) {
        $status = [BcmBrowserQa.Native]::Interactive($session,$sid,(Join-Path $env:SystemRoot 'explorer.exe'))
        if ($status -cne 'ActiveOwnedExplorerDesktop') {
            $desktopStayedActive=$false
            break
        }
        $now = [BcmBrowserQa.Native]::Probe($browser,$sid,$session,$title)
        $visibleNow=$now.Processes -gt 0 -and $now.ExpectedVisibleTitles -gt 0
        if ($visibleNow) { $provenVisible=$true }
        if (Test-Path -LiteralPath $record) {
            $text=Read-Receipt $record
            $proof=ReceiptState $text $Tool $family
            if ($proof.rejected) { Emit 'FAIL' 'InvalidOrNonRedactedReceipt' $family $provenVisible $false $accepted }
            if ($proof.fallback) { Emit 'NOT_VERIFIED' 'AppReportedManualFallback' $family $provenVisible $false $accepted }
            $ownedApp=$proof.sender -gt 0 -and [BcmBrowserQa.Native]::OwnedImage($proof.sender,$session,$exe,$sid)
            $accepted=$ownedApp -and $proof.accepted
            $sawDocument=$accepted -and $proof.document
            $provenReady=$sawDocument -and $proof.ready
            if ($accepted -and $provenReady -and $visibleNow) { $matchingReadyAndVisible=$true; break }
        }
        Start-Sleep -Milliseconds 300
    }
} catch { Emit 'NOT_VERIFIED' 'BrowserEvidenceUnavailable' $family $provenVisible $provenReady $accepted }

if ($started -and $desktopStayedActive -and $matchingReadyAndVisible) {
    try {
        $unchanged = [BcmBrowserQa.Native]::ProtocolHandler()
        if (-not $unchanged -or (PlainFile $unchanged).FullName -ine $browser) {
            Emit 'NOT_VERIFIED' 'DefaultHandlerChangedDuringTest' $family $true $true $true
        }
    } catch { Emit 'NOT_VERIFIED' 'CurrentDefaultHandlerUnavailable' $family $true $true $true }
    Emit 'PASS' 'InstalledShortcutOpenedReadyVisibleDefaultBrowser' $family $true $true $true
}
if (-not $desktopStayedActive) { Emit 'NOT_VERIFIED' 'DesktopBecameInactive' $family $provenVisible $provenReady $accepted }
if ($provenVisible -and -not $provenReady) { Emit 'NOT_VERIFIED' 'TitleOnlyNoCorrelatedReadiness' $family $true $false $accepted }
if ($accepted -and -not $sawDocument) { Emit 'NOT_VERIFIED' 'DispatchedNoBrowserDocument' $family $provenVisible $false $true }
if ($sawDocument -and -not $provenReady) { Emit 'NOT_VERIFIED' 'BrowserDocumentNoReadySignal' $family $provenVisible $false $true }
if ($provenReady) { Emit 'NOT_VERIFIED' 'ReadyReceiptNoVisibleNativeTitle' $family $false $true $true }
Emit 'NOT_VERIFIED' 'NoCorrelatedReceiptOrBrowserFirstRun' $family $provenVisible $false $false
