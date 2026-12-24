param([Parameter(Mandatory=$true)][string]$CandidateDir,[switch]$VerifyOnly)
$ErrorActionPreference = 'Stop'
$expected = 'XCE-4.3.0-preview.7-Windows-x64-Unsigned-Setup.exe'
$items = @(Get-ChildItem -LiteralPath $CandidateDir -Force)
if ((@($items.Name | Sort-Object) -join ',') -cne (@(@($expected,'result.json') | Sort-Object) -join ',')) {
    throw 'Unexpected artifact inventory'
}
$receipt = Get-Content -LiteralPath (Join-Path $CandidateDir 'result.json') -Raw | ConvertFrom-Json
$exe = Join-Path $CandidateDir $expected
$size = (Get-Item -LiteralPath $exe).Length
$sha = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
$signature = Get-AuthenticodeSignature -LiteralPath $exe
if ($env:EXPECTED_SHA -cnotmatch '^[0-9a-f]{64}$' -or $env:EXPECTED_MANIFEST -cnotmatch '^[0-9a-f]{64}$' -or
    $env:EXPECTED_BYTES -cnotmatch '^[1-9][0-9]{0,8}$' -or $sha -ine $env:EXPECTED_SHA -or
    $size -ne [int64]$env:EXPECTED_BYTES -or $receipt.file -cne $expected -or $receipt.commit -cne $env:SOURCE_SHA -or
    $receipt.sha256 -cne $env:EXPECTED_SHA -or $receipt.manifest -cne $env:EXPECTED_MANIFEST -or
    $receipt.size -ne $size -or $receipt.native -cne 'NOT_RUN' -or $receipt.signature -cne 'UNSIGNED' -or
    $receipt.bundled_cpython -ne $false -or $receipt.bundled_wheels -ne $false -or $signature.Status -ne 'NotSigned') {
    throw 'Wrong exact candidate, downstream SHA/size, app manifest, signature, or distribution boundary'
}
Write-Host "PASS exact native artifact hash, size, build provenance, expected unsigned status."
if ($VerifyOnly) { return }
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:GITHUB_REPOSITORY -cne 'BCM98/XCE-Engine-Public' -or
    $env:GITHUB_REF -cne 'refs/heads/qa/xce-preview7-windows') { throw 'Hosted refusal fixture scope' }
if ($env:RUNNER_ENVIRONMENT -cne 'github-hosted') { throw 'Do not execute refusal fixture outside GitHub hosted QA' }
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$admin = [Security.Principal.WindowsPrincipal]::new($id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$start = @{ FilePath = $exe; ArgumentList = '/S'; PassThru = $true }
$p = Start-Process @start
if (!$p.WaitForExit(20000)) { throw 'Policy or silent refusal did not resolve; no retries or policy changes' }
$want = if ($admin) { 51 } else { 59 }
if ($p.ExitCode -ne $want) { throw "Expected fail-closed exit $want, got $($p.ExitCode)" }
Write-Host "PASS native refuse-admin-or-silent guard (exit $want). Core consent, install, launcher UI and uninstall NOT RUN."

