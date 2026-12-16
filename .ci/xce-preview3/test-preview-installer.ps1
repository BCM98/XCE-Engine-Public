#requires -Version 7.2
<#
Run only in a fresh, disposable, non-administrator Windows Server 2022 x64 user.
Requires local candidate; does not acquire files, elevate, or change OS protections.
Do not run directly as the GitHub runner's default administrator. A separately
authorized VM/runner setup must provide a standard user with its own profile.
Supply pins from reviewed Linux build evidence, not data from the candidate.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $Installer,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string] $InstallerSHA256,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string] $ManifestSHA256,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{40}$')][string] $Commit,
    [Parameter(Mandatory)][ValidateRange(1, 20000)][int] $ExpectedFiles
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Require([bool] $Condition, [string] $Reason) {
    if (-not $Condition) { throw $Reason }
}

function IsReparse([IO.FileSystemInfo] $Item) {
    return ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0
}

function NormalRoot([string] $Path) {
    $here = Get-Item -LiteralPath $Path -Force
    Require ($here -is [IO.DirectoryInfo]) 'Invalid base directory'
    $start = $here.FullName
    while ($null -ne $here) {
        Require ($here -is [IO.DirectoryInfo] -and -not (IsReparse $here)) 'Linked or invalid test directory'
        $here = $here.Parent
    }
    return $start
}

function Invoke-Local([string] $Exe, [string[]] $Arguments,
                       [int] $DeadlineSec = 120, [int[]] $ExpectedExit = @(0),
                       [bool] $Capture = $false, [string] $Stage = 'process') {
    $item = Get-Item -LiteralPath $Exe -Force
    Require ($item -is [IO.FileInfo] -and -not (IsReparse $item)) 'Invalid executable'
    $null = NormalRoot $item.DirectoryName
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $item.FullName
    $info.WorkingDirectory = $item.DirectoryName
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $Capture
    $info.RedirectStandardError = $Capture
    $info.Environment['XCE_NO_BROWSER'] = '1'
    foreach ($argument in $Arguments) { $info.ArgumentList.Add($argument) }
    $proc = [Diagnostics.Process]::new()
    $proc.StartInfo = $info
    try {
        Require $proc.Start() "$Stage could not start"
        $null = $proc.Handle # retain the native process handle before using ExitCode
        if ($Capture) {
            $stdoutTask = $proc.StandardOutput.ReadToEndAsync()
            $stderrTask = $proc.StandardError.ReadToEndAsync()
        }
        if (-not $proc.WaitForExit($DeadlineSec * 1000)) {
            $proc.Kill($true)
            $null = $proc.WaitForExit(2000)
            throw "$Stage timed out"
        }
        $code = $proc.ExitCode
        Require ($code -in $ExpectedExit) "$Stage exit=$code (wanted: $ExpectedExit)"
        if ($Capture) {
            Require $stdoutTask.Wait(2000) "$Stage output incomplete"
            Require $stderrTask.Wait(2000) "$Stage errors incomplete"
            return $stdoutTask.GetAwaiter().GetResult()
        }
    } finally {
        $proc.Dispose()
    }
}

function Snapshot-Paths {
    return @{
        User = [Environment]::GetEnvironmentVariable('PATH', 'User')
        System = [Environment]::GetEnvironmentVariable('PATH', 'Machine')
        Current = [Environment]::GetEnvironmentVariable('PATH', 'Process')
    }
}

function Check-Paths($Before) {
    $now = Snapshot-Paths
    foreach ($scope in $Before.Keys) {
        Require ($Before[$scope] -ceq $now[$scope]) "PATH changed: $scope"
    }
}

function Verify-Install([string] $AppDirectory) {
    $app = NormalRoot $AppDirectory
    $manifestPath = Join-Path $app 'manifest.json'
    $manifestFile = Get-Item -LiteralPath $manifestPath -Force
    Require ($manifestFile -is [IO.FileInfo] -and -not (IsReparse $manifestFile)) 'Linked or invalid manifest'
    Require ((Get-FileHash -LiteralPath $manifestPath -Algorithm SHA256).Hash -ieq $ManifestSHA256) 'Manifest pin mismatch'
    $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json -AsHashtable
    Require ($manifest.commit -ceq $Commit.ToLowerInvariant() -and
        $manifest.version -ceq '4.3.0-preview.3' -and
        $manifest.channel -ceq 'preview' -and $manifest.target -ceq 'Windows-x64') 'Wrong payload metadata'
    Require ((@($manifest.modules | Sort-Object) -join '|') -ceq 'CORE|SDK|STUDIO' -and
        (@($manifest.optional) -join '|') -ceq 'FACTORY') 'Unexpected bundled module'
    Require ($manifest.files.Count -eq $ExpectedFiles) 'Unexpected inventory size'
    $records = @(Get-ChildItem -LiteralPath $app -Recurse -Force)
    $unsupported = @($records | Where-Object { $_ -isnot [IO.FileInfo] -and $_ -isnot [IO.DirectoryInfo] })
    Require ($unsupported.Count -eq 0) 'Unexpected filesystem entry'
    $badLink = @($records | Where-Object { IsReparse $_ })
    Require ($badLink.Count -eq 0) 'Reparse point detected inside media'
    $files = @($records | Where-Object { $_ -is [IO.FileInfo] })
    Require ($files.Count -eq ($ExpectedFiles + 1)) 'Unexpected files in media'
    foreach ($file in $files) {
        $relative = [IO.Path]::GetRelativePath($app, $file.FullName).Replace('\','/')
        if ($relative -ceq 'manifest.json') { continue }
        Require ($manifest.files.Contains($relative) -and $manifest.files[$relative] -cmatch '^[0-9a-f]{64}$') 'Unlisted payload path or invalid digest'
        Require ((Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ieq $manifest.files[$relative]) 'Payload hash mismatch'
    }
}

Require ($IsWindows -and [Environment]::Is64BitProcess -and
         [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString() -eq 'X64' -and
         [Environment]::OSVersion.Version.Build -eq 20348) 'Use Windows Server 2022 x64 and PowerShell x64'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
Require ($identity.User.Value -notin @('S-1-5-18','S-1-5-19','S-1-5-20')) 'Use an isolated standard user'
Require ('S-1-5-32-544' -notin @($identity.Groups | ForEach-Object { $_.Value })) 'Administrator group present; refusing to run'
Require (-not ([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)) 'Administrator token'
$Local = NormalRoot ([Environment]::GetFolderPath('LocalApplicationData'))
$HomeBase = NormalRoot ([Environment]::GetFolderPath('UserProfile'))
Require ($Local -ieq $env:LOCALAPPDATA -and
         $Local.StartsWith(($HomeBase + '\'), [StringComparison]::OrdinalIgnoreCase)) 'Invalid test profile'
$InstallBase = Join-Path $Local 'XCE-Public-4.3-p3'
$App = Join-Path $InstallBase 'app'
$Workspace = Join-Path $HomeBase 'XCE-Public-Workspace'
$Registry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\XCE-Public-4.3-p3'
$LinkName = 'XCE Public 4.3.0-preview.3.lnk'
$Programs = NormalRoot ([Environment]::GetFolderPath('Programs'))
$Desktop = NormalRoot ([Environment]::GetFolderPath('DesktopDirectory'))
$Links = @((Join-Path $Programs $LinkName), (Join-Path $Desktop $LinkName))
foreach ($unused in (@($InstallBase, $Registry, $Workspace) + $Links)) {
    Require (-not (Test-Path -LiteralPath $unused)) 'Use a fresh user profile; existing XCE path'
}
$Candidate = Get-Item -LiteralPath $Installer -Force
Require ($Candidate -is [IO.FileInfo] -and -not (IsReparse $Candidate)) 'Invalid test asset'
$null = NormalRoot $Candidate.DirectoryName
Require ((Get-FileHash -LiteralPath $Candidate.FullName -Algorithm SHA256).Hash -ieq $InstallerSHA256) 'Installer pin mismatch'
$BeforePaths = Snapshot-Paths

Invoke-Local -Exe $Candidate.FullName -Arguments @('/S','/XCE-UPDATE-1') -DeadlineSec 60 -ExpectedExit @(52) -Stage 'unsigned-update-denial'
foreach ($unused in (@($InstallBase, $Registry, $Workspace) + $Links)) {
    Require (-not (Test-Path -LiteralPath $unused)) 'Unattended command changed the installation'
}
Check-Paths $BeforePaths
Write-Host 'PASS: exact installer, disposable standard user, unattended setup refused without state changes'

Invoke-Local -Exe $Candidate.FullName -Arguments @('/S') -DeadlineSec 480 -Stage 'manual-per-user-setup'
Verify-Install $App
$Product = Get-ItemProperty -LiteralPath $Registry
Require ($Product.InstallLocation -ieq $InstallBase -and
         $Product.DisplayVersion -ceq '4.3.0-preview.3' -and
         $Product.DisplayIcon -ieq ((Join-Path $App 'xce.ico') + ',0')) 'Wrong per-user registration'
$Python = Join-Path $App 'runtime\python.exe'
$Start = Join-Path $App 'start.py'
$Shell = New-Object -ComObject WScript.Shell
foreach ($link in $Links) {
    $file = Get-Item -LiteralPath $link -Force
    Require ($file -is [IO.FileInfo] -and -not (IsReparse $file)) 'Linked or invalid shortcut'
    $shortcut = $Shell.CreateShortcut($link)
    Require ($shortcut.TargetPath -ieq $Python -and
        $shortcut.Arguments -ieq ('-I -B -X utf8 "' + $Start + '" launcher') -and
        ($shortcut.IconLocation -replace '\s*,\s*([0-9]+)$', ',$1') -ieq ((Join-Path $App 'xce.ico') + ',0')) 'Wrong shortcut'
}
foreach ($action in @('dependencies','doctor','audit')) {
    $json = Invoke-Local -Exe $Python -Arguments @('-I','-B','-X','utf8',$Start,$action) -Stage $action -Capture $true -DeadlineSec 120
    $obj = $json | ConvertFrom-Json -AsHashtable
    Require ($null -ne $obj -and $obj.Count -gt 0) 'Missing CLI JSON'
    if ($action -ceq 'dependencies') {
        Require ($obj.Count -eq 6) 'Six core dependencies required'
    } elseif ($action -ceq 'audit') {
        Require ($obj.entries -gt 0 -and $obj.technologies -gt 0) 'Catalog audit did not pass'
    }
}
Verify-Install $App
Check-Paths $BeforePaths
Write-Host 'PASS: per-user install, inventory, Start/Desktop shortcuts, registration, dependencies, doctor and audit'

# The workspace must be newly created by this fixture and lies outside the managed app directory.
Require (-not (Test-Path -LiteralPath $Workspace)) 'Unexpected workspace'
$null = New-Item -Path $Workspace -ItemType Directory
$projects = New-Item -Path (Join-Path $Workspace 'projects') -ItemType Directory
$sentinel = Join-Path $projects.FullName 'qa-retain.txt'
[IO.File]::WriteAllText($sentinel, 'Public preview QA workspace fixture')
$sentinelHash = (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash
$Uninstall = Join-Path $InstallBase 'Uninstall.exe'
Invoke-Local -Exe $Uninstall -Arguments @('/S') -Stage 'uninstall-start' -DeadlineSec 180
$wait = [Diagnostics.Stopwatch]::StartNew()
while (($wait.Elapsed.TotalSeconds -lt 120) -and
       ((Test-Path -LiteralPath $InstallBase) -or (Test-Path -LiteralPath $Registry))) {
    Start-Sleep -Milliseconds 250
}
foreach ($gone in (@($InstallBase, $Registry) + $Links)) {
    Require (-not (Test-Path -LiteralPath $gone)) 'Uninstall did not complete'
}
Require ((Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -ceq $sentinelHash) 'Workspace data changed'
Check-Paths $BeforePaths
Write-Host 'PASS: uninstall removed managed contents, retained fixture data and preserved PATH'
