param(
    [Parameter(Mandatory = $true)]
    [ValidateScript({ Test-Path -LiteralPath $_ -PathType Leaf })]
    [string]$ApkPath
)

$resolved = (Resolve-Path -LiteralPath $ApkPath).Path
$hash = Get-FileHash -LiteralPath $resolved -Algorithm SHA256
$checksumPath = "$resolved.sha256"
"$($hash.Hash.ToLowerInvariant())  $([System.IO.Path]::GetFileName($resolved))" |
    Set-Content -LiteralPath $checksumPath -Encoding ascii

Write-Output "APK: $resolved"
Write-Output "SHA256: $($hash.Hash.ToLowerInvariant())"
Write-Output "Checksum file: $checksumPath"
