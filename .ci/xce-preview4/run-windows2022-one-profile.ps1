#requires -Version 7.2
<#
Offline QA for a GitHub-hosted windows-2022 XCE release job only.
Give the job 22 minutes. The controller is already privileged solely to create
one random disposable account for this candidate. Programs run non-elevated.
No downloading, OS policy changes, existing user access or external log upload.
#>
[CmdletBinding()]
param(
 [Parameter(Mandatory)][string] $Installer,
 [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string] $InstallerSHA256,
 [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string] $ManifestSHA256,
 [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{40}$')][string] $Commit,
 [Parameter(Mandatory)][ValidateRange(1,20000)][int] $ExpectedFiles
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Require([bool] $Ok, [string] $Reason) { if (-not $Ok) { throw $Reason } }
function Assert-NoLinks([string] $Path) {
    $item = Get-Item -LiteralPath $Path -Force
    while ($null -ne $item) {
        Require ($item -is [IO.DirectoryInfo] -and -not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'Unsafe fixture path'
        $item = $item.Parent
    }
}
function Check-Pin([string] $Path, [string] $Pin) {
    $file = Get-Item -LiteralPath $Path -Force
    Require ($file -is [IO.FileInfo] -and -not ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'Invalid QA input'
    Assert-NoLinks $file.DirectoryName
    Require ((Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ieq $Pin) 'QA input SHA-256 mismatch'
}

Require ($IsWindows -and [Environment]::Is64BitProcess -and
    [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString() -eq 'X64' -and
    [Environment]::OSVersion.Version.Build -eq 20348 -and
    $env:GITHUB_ACTIONS -ceq 'true' -and $env:RUNNER_ENVIRONMENT -ceq 'github-hosted' -and
    $env:GITHUB_REPOSITORY -ieq 'BCM98/XCE-Engine-Public') 'Requires an authorized GitHub-hosted XCE windows-2022 job'
$who = [Security.Principal.WindowsIdentity]::GetCurrent()
Require ($who.User.Value -notin @('S-1-5-18','S-1-5-19','S-1-5-20')) 'Requires a controller with a user logon'
Require (([Security.Principal.WindowsPrincipal]::new($who)).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)) 'Missing existing QA account-management access'
Require ((Get-CimInstance -ClassName Win32_Service -Filter "Name='seclogon'").StartMode -ne 'Disabled') 'Secondary Logon disabled; no changes made'

$testsSHA = '0d1280e40f4528c6682799858d897941f4a8367126104a15b77bbe89f62ed3b9'
$test = Join-Path $PSScriptRoot 'test-preview-installer.ps1'
$helper = Join-Path $PSScriptRoot 'DesktopEvidence.cs'
$probe = Join-Path $PSScriptRoot 'test-default-browser-window.ps1'
$helperSHA = '56f36e0cd8585b3f679b14e0f8ed0ac04890930208616446b81379496e1a08e2'
$probeSHA = 'ee7f45609636b3fe1960cf3f7bdd37b6ded961ef4f62b27c2ce919a00424640c'
$inputPath = (Get-Item -LiteralPath $Installer -Force).FullName
Check-Pin $inputPath $InstallerSHA256
Check-Pin $test $testsSHA
Check-Pin $helper $helperSHA
Check-Pin $probe $probeSHA
$pwsh = Join-Path $PSHOME 'pwsh.exe'
$programFiles = [Environment]::GetFolderPath('ProgramFiles')
Require ($pwsh.StartsWith(($programFiles + '\'),[StringComparison]::OrdinalIgnoreCase)) 'Requires the hosted runner PowerShell'
Assert-NoLinks $PSHOME
$profilesBase = [Environment]::ExpandEnvironmentVariables(
    (Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList').ProfilesDirectory)
Assert-NoLinks $profilesBase
$data = [Environment]::GetFolderPath('CommonApplicationData')
Assert-NoLinks $data
$qa = Join-Path $data ('XCE-QA-' + [guid]::NewGuid().ToString('N'))
Require (-not (Test-Path -LiteralPath $qa)) 'QA path already exists'

function Add-FolderAccess($Acl,[Security.Principal.SecurityIdentifier] $Sid,
                          [Security.AccessControl.FileSystemRights] $Rights) {
    $rule = [Security.AccessControl.FileSystemAccessRule]::new($Sid,$Rights,
        [Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit',
        [Security.AccessControl.PropagationFlags]::None,
        [Security.AccessControl.AccessControlType]::Allow)
    $Acl.AddAccessRule($rule)
}
function New-Password {
    $qaSecurePassword = [Security.SecureString]::new()
    foreach ($alphabet in @('ABCDEFGHJKLMNPQRSTUVWXYZ','abcdefghjkmnpqrstuvwxyz','123456789','!@#%^&*+=?')) {
        $qaSecurePassword.AppendChar($alphabet[([Security.Cryptography.RandomNumberGenerator]::GetInt32($alphabet.Length))])
    }
    $all = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz123456789!@#%^&*+=?'
    for ($j=0; $j -lt 36; $j++) { $qaSecurePassword.AppendChar($all[([Security.Cryptography.RandomNumberGenerator]::GetInt32($all.Length))]) }
    $qaSecurePassword.MakeReadOnly()
    return $qaSecurePassword
}

function Invoke-Worker([string] $Name, [Security.SecureString] $Password,
                       [Security.Principal.SecurityIdentifier] $Sid, [int] $Index) {
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $pwsh
    $start.UseShellExecute = $false
    $start.WorkingDirectory = $qa
    $start.Domain = [Environment]::MachineName
    $start.UserName = $Name
    $start.Password = $Password
    $start.LoadUserProfile = $true
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    # Do not access .Environment: CreateProcessWithLogonW constructs the
    # named user's environment instead of passing controller variables.
    foreach ($arg in @('-STA','-NoLogo','-NoProfile','-NonInteractive','-File',$driver,
            '-UserSID',$Sid.Value,'-Installer',$staged,'-InstallerSHA256',$InstallerSHA256,
            '-ManifestSHA256',$ManifestSHA256,'-Commit',$Commit,'-ExpectedFiles',[string]$ExpectedFiles)) {
        $start.ArgumentList.Add($arg)
    }
    $proc = [Diagnostics.Process]::new()
    $proc.StartInfo = $start
    try {
        Require $proc.Start() "Profile $Index did not launch"
        $null = $proc.Handle
        $proc.StandardInput.Close()
        $ot = $proc.StandardOutput.ReadToEndAsync()
        $et = $proc.StandardError.ReadToEndAsync()
        if (-not $proc.WaitForExit(1030000)) {
            $proc.Kill($true)
            $null = $proc.WaitForExit(3000)
            throw "Profile $Index timed out"
        }
        $rc = $proc.ExitCode
        Require $ot.Wait(3000) "Profile $Index lost output"
        Require $et.Wait(3000) "Profile $Index lost error stream"
        $lines = @(($ot.GetAwaiter().GetResult() -replace '\x1b\[[0-?]*[ -/]*[@-~]','') -split '\r?\n' | ForEach-Object { $_.Trim() })
        $evidence=@($lines | Where-Object { $_ -cmatch '^XCE_QA4_GUI=(PASS|FAIL|NOT_RUN|NOT_VERIFIED) SHELL=(PASS|NOT_RUN|NOT_VERIFIED) ATTEMPTS=[01]$' })
        if ($evidence.Count -eq 1) { Write-Host $evidence[0] }
        if ($rc -ne 0) {
            $errors = $et.GetAwaiter().GetResult() -replace '\x1b\[[0-?]*[ -/]*[@-~]',''
            # Report only fixed reviewed fixture errors. Never forward arbitrary output.
            $codes = '(?:unsigned-update-denial|manual-per-user-setup|dependencies|doctor|audit|uninstall-start) exit=[0-9]+|Manifest pin mismatch|Payload hash mismatch|Unexpected files in media|Wrong shortcut|Wrong per-user registration|Uninstall did not complete|Workspace data changed|PATH changed: (?:User|System|Current)|Missing CLI JSON|Fixture profile does not match'
            $items = [regex]::Matches($errors,$codes)
            $detail = (($items | ForEach-Object Value | Select-Object -Unique -First 3) -join '; ')
            throw "Standard user $Index test exit $rc. $detail"
        }
        Require ($evidence.Count -eq 1) 'Missing one-shot browser result'
        foreach ($line in $passLines) { Require ($line -cin $lines) "Profile $Index lacks expected steps" }
        Write-Host "PASS: native Windows preview lifecycle in new standard-user profile $Index"
    } finally {
        $proc.Dispose()
    }
}

$driverText = @'
[CmdletBinding()]
param(
 [Parameter(Mandatory)][string] $UserSID,
 [Parameter(Mandatory)][string] $Installer,
 [Parameter(Mandatory)][string] $InstallerSHA256,
 [Parameter(Mandatory)][string] $ManifestSHA256,
 [Parameter(Mandatory)][string] $Commit,
 [Parameter(Mandatory)][int] $ExpectedFiles
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne $UserSID) {
    throw 'Fixture profile does not match'
}
$homePath = [Environment]::GetFolderPath('UserProfile')
if ($env:USERPROFILE -ine $homePath -or -not [IO.Path]::IsPathFullyQualified($homePath)) {
    throw 'Fixture profile does not match'
}
foreach ($name in @('DesktopDirectory','Programs')) {
    $path = [Environment]::GetFolderPath($name,'DoNotVerify')
    if (-not $path.StartsWith(($homePath+'\'),[StringComparison]::OrdinalIgnoreCase)) {
        throw 'Fixture profile does not match'
    }
    for ($d=[IO.DirectoryInfo]::new($path); $null -ne $d; $d=$d.Parent) {
        if ($d.Exists -and ($d.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Fixture profile does not match'
        }
    }
    $null = [IO.Directory]::CreateDirectory($path)
}
Remove-Item Env:XCE_HOME -ErrorAction SilentlyContinue
Remove-Item Env:XCE_PROFILE -ErrorAction SilentlyContinue
$argsForTest = @{
    Installer=$Installer; InstallerSHA256=$InstallerSHA256; ManifestSHA256=$ManifestSHA256
    Commit=$Commit; ExpectedFiles=$ExpectedFiles; UserSID=$UserSID
}
& (Join-Path $PSScriptRoot 'test-preview-installer.ps1') @argsForTest
'@

$passLines = @(
 'PASS: exact installer, disposable standard user, unattended setup refused without state changes',
 'PASS: per-user install, inventory, Start/Desktop shortcuts, registration, dependencies, doctor and audit',
 'PASS: uninstall removed managed contents, retained fixture data and preserved PATH'
)
Write-Host 'QA controller preflight and local source/hash checks passed'
$stageFiles = @('preview.exe','test-preview-installer.ps1','run-profile.ps1','DesktopEvidence.cs','test-default-browser-window.ps1')
$staged,$copiedTest,$driver,$copiedHelper,$copiedProbe = $stageFiles | ForEach-Object { Join-Path $qa $_ }
$created = $false
$accounts = [Collections.Generic.List[object]]::new()
$failures = [Collections.Generic.List[string]]::new()
try {
    $null = New-Item -Path $qa -ItemType Directory
    $created = $true
    $acl = [Security.AccessControl.DirectorySecurity]::new()
    $acl.SetAccessRuleProtection($true,$false)
    Add-FolderAccess $acl $who.User FullControl
    Add-FolderAccess $acl ([Security.Principal.SecurityIdentifier]::new('S-1-5-18')) FullControl
    Add-FolderAccess $acl ([Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')) FullControl
    Set-Acl -LiteralPath $qa -AclObject $acl
    Copy-Item -LiteralPath $inputPath -Destination $staged
    Copy-Item -LiteralPath $test -Destination $copiedTest
    Copy-Item -LiteralPath $helper -Destination $copiedHelper
    Copy-Item -LiteralPath $probe -Destination $copiedProbe
    [IO.File]::WriteAllText($driver,$driverText)
    Check-Pin $staged $InstallerSHA256
    Check-Pin $copiedTest $testsSHA

    $group = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-545')
    $admins = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
    foreach ($i in @(1)) {
        try {
            $name = 'xceqa-' + [guid]::NewGuid().ToString('N').Substring(0,12)
            Require ($null -eq (Get-LocalUser -Name $name -ErrorAction SilentlyContinue) -and
                -not (Test-Path -LiteralPath (Join-Path $profilesBase $name))) 'Temporary account collision'
            $qaSecurePassword = New-Password
            try {
                $creation = @{
                    Name=$name; Password=$qaSecurePassword; AccountExpires=[datetime]::Now.AddMinutes(25)
                    UserMayNotChangePassword=$true; Description='Disposable XCE public preview QA only'
                }
                $account = New-LocalUser @creation
                $accounts.Add($account)
                $sid = $account.SID
                $existing = @(Get-LocalGroupMember -SID $group | Where-Object { $_.SID.Value -ceq $sid.Value })
                if ($existing.Count -eq 0) { Add-LocalGroupMember -SID $group -Member $account }
                $privileged = @(Get-LocalGroupMember -SID $admins | Where-Object { $_.SID.Value -ceq $sid.Value })
                Require ($privileged.Count -eq 0) 'Fixture entered administrator group'
                Add-FolderAccess $acl $sid ReadAndExecute
                Set-Acl -LiteralPath $qa -AclObject $acl
                Check-Pin $staged $InstallerSHA256
                Check-Pin $copiedTest $testsSHA
                Check-Pin $copiedHelper $helperSHA
                Check-Pin $copiedProbe $probeSHA
                Write-Host "QA launching isolated standard-user profile $i"
                Invoke-Worker $name $qaSecurePassword $sid $i
            } finally {
                $qaSecurePassword.Dispose()
            }
        } catch {
            # Keep internal diagnostics short; never write unparsed worker output.
            $safe = $_.Exception.Message -replace '[\r\n\x1b]',' '
            $failures.Add(('Profile '+$i+': '+$safe.Substring(0,[Math]::Min(240,$safe.Length))))
        }
    }
} finally {
    foreach ($account in $accounts) {
        $id = $account.SID.Value
        try {
            $qaProfile = Get-CimInstance -ClassName Win32_UserProfile -Filter "SID='$id'"
            if ($null -ne $qaProfile) {
                Require (-not $qaProfile.Special -and -not $qaProfile.Loaded -and $qaProfile.SID -ceq $id -and
                    $qaProfile.LocalPath.StartsWith(($profilesBase+'\'),[StringComparison]::OrdinalIgnoreCase) -and
                    ([IO.Path]::GetFileName($qaProfile.LocalPath) -ieq $account.Name)) 'Refusing cleanup of unexpected profile'
                Assert-NoLinks $qaProfile.LocalPath
                Remove-CimInstance -InputObject $qaProfile
            }
        } catch {
            $failures.Add('Fixture profile cleanup did not finish before runner disposal')
        }
        try {
            Remove-LocalUser -SID $account.SID
        } catch {
            $failures.Add('Fixture account cleanup did not finish before runner disposal')
        }
    }
    if ($created) {
        try {
            Assert-NoLinks $qa
            foreach ($f in $stageFiles) {
                $p = Join-Path $qa $f
                if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force }
            }
            Require (@(Get-ChildItem -LiteralPath $qa -Force).Count -eq 0) 'Unexpected fixture output'
            [IO.Directory]::Delete($qa,$false)
        } catch {
            $failures.Add('Staged test files could not be cleared before runner disposal')
        }
    }
}
if ($failures.Count) {
    foreach ($problem in $failures) { Write-Host $problem }
    throw 'At least one native test or fixture cleanup did not complete'
}
Write-Host 'PASS: one Windows standard-user install/audit/uninstall and isolated fixture cleanup'
