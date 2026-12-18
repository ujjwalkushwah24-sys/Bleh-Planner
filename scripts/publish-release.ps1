param(
    [Parameter(Mandatory = $true)] [ValidatePattern('^\d+\.\d+\.\d+$')] [string]$Version,
    [Parameter(Mandatory = $true)] [ValidateScript({ Test-Path -LiteralPath $_ -PathType Leaf })] [string]$ApkPath,
    [Parameter(Mandatory = $true)] [ValidatePattern('^https://github\.com/.+/releases/tag/v\d+\.\d+\.\d+$')] [string]$ReleaseUrl,
    [Parameter(Mandatory = $true)] [ValidatePattern('^https://github\.com/.+/releases/download/v\d+\.\d+\.\d+/.+\.apk$')] [string]$ApkUrl,
    [Parameter(Mandatory = $true)] [ValidatePattern('^https://.+')] [string]$ApiUrl,
    [switch]$Publish
)

$resolvedApk = (Resolve-Path -LiteralPath $ApkPath).Path
$hash = (Get-FileHash -LiteralPath $resolvedApk -Algorithm SHA256).Hash.ToLowerInvariant()
$manifestPath = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) '..\website\release-manifest.json'
$manifest = [ordered]@{
    published = $true
    version = $Version
    apk_url = $ApkUrl
    release_url = $ReleaseUrl
    sha256 = $hash
    api_url = if ($ApiUrl.EndsWith('/')) { $ApiUrl } else { "$ApiUrl/" }
    published_at = (Get-Date).ToUniversalTime().ToString('o')
}
$manifest | ConvertTo-Json | Set-Content -LiteralPath $manifestPath -Encoding utf8

Write-Output "Prepared release manifest: $manifestPath"
Write-Output "Version: $Version"
Write-Output "SHA256: $hash"
Write-Output "Publish flag: $Publish"
if (-not $Publish) {
    Write-Output "Dry run only. Upload the APK and checksum to GitHub Releases, then rerun with -Publish after verifying both URLs."
    exit 0
}
throw "Remote publishing is intentionally not automated in this script. Upload through the authenticated GitHub release workflow, then run the website validator."
