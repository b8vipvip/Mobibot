[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string[]]$Path,
    [string]$CertificatePath = $env:MOBIBOT_WINDOWS_SIGNING_CERTIFICATE_PATH,
    [string]$CertificatePassword = $env:MOBIBOT_WINDOWS_SIGNING_CERTIFICATE_PASSWORD,
    [string]$ExpectedCertificateSha256 = $env:MOBIBOT_WINDOWS_EXPECTED_CERTIFICATE_SHA256,
    [string]$TimestampUrl = $env:MOBIBOT_WINDOWS_TIMESTAMP_URL,
    [switch]$RequireSignature,
    [switch]$RequireTimestamp
)

$ErrorActionPreference = "Stop"

$provided = @(
    -not [string]::IsNullOrWhiteSpace($CertificatePath),
    -not [string]::IsNullOrWhiteSpace($CertificatePassword),
    -not [string]::IsNullOrWhiteSpace($ExpectedCertificateSha256)
)
$complete = $provided -notcontains $false

if (($provided -contains $true) -and -not $complete) {
    throw "Windows Authenticode 签名凭据不完整，必须同时提供 PFX 路径、密码和预期证书 SHA-256"
}
if ($RequireSignature -and -not $complete) {
    throw "已要求 Windows 正式签名，但缺少完整签名凭据"
}
if ($RequireTimestamp -and [string]::IsNullOrWhiteSpace($TimestampUrl)) {
    throw "Windows 正式签名必须配置可信 RFC 3161 时间戳服务"
}
if (-not $complete) {
    Write-Output "MOBIBOT_WINDOWS_SIGNING=not-configured"
    return
}
if ($ExpectedCertificateSha256 -notmatch '^[0-9a-fA-F]{64}$') {
    throw "Windows 预期签名证书 SHA-256 格式无效"
}
if ($RequireTimestamp -and $TimestampUrl -notmatch '^https://') {
    throw "正式签名时间戳 URL 必须使用 HTTPS"
}

$certificate = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new(
    $CertificatePath,
    $CertificatePassword,
    [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet
)
try {
    $certificateSha256 = [Convert]::ToHexString(
        [System.Security.Cryptography.SHA256]::HashData($certificate.RawData)
    ).ToLowerInvariant()
    if ($certificateSha256 -ne $ExpectedCertificateSha256.ToLowerInvariant()) {
        throw "PFX 内证书身份与独立预期 SHA-256 不一致"
    }

    $sdkRoots = @(
        (Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"),
        (Join-Path $env:ProgramFiles "Windows Kits\10\bin")
    ) | Where-Object { Test-Path -LiteralPath $_ -PathType Container }
    $signTool = $sdkRoots |
        ForEach-Object {
            Get-ChildItem -LiteralPath $_ -Directory -ErrorAction SilentlyContinue |
                Sort-Object -Property Name -Descending |
                ForEach-Object {
                    $candidate = Join-Path $_.FullName "x64\signtool.exe"
                    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                        Get-Item -LiteralPath $candidate
                    }
                }
        } |
        Select-Object -First 1
    if (-not $signTool) {
        throw "Windows SDK signtool.exe 未找到"
    }

    foreach ($target in $Path) {
        $resolved = (Resolve-Path -LiteralPath $target -ErrorAction Stop).Path
        $item = Get-Item -LiteralPath $resolved -Force
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "签名目标必须是普通文件：$resolved"
        }

        $signArguments = @(
            "sign", "/fd", "SHA256", "/f", $CertificatePath,
            "/p", $CertificatePassword
        )
        if (-not [string]::IsNullOrWhiteSpace($TimestampUrl)) {
            $signArguments += @("/tr", $TimestampUrl, "/td", "SHA256")
        }
        $signArguments += $resolved
        & $signTool.FullName @signArguments
        if ($LASTEXITCODE -ne 0) {
            throw "Authenticode 签名失败：$resolved"
        }

        $verifyArguments = @("verify", "/pa", "/all")
        if ($RequireTimestamp) {
            $verifyArguments += "/tw"
        }
        $verifyArguments += $resolved
        & $signTool.FullName @verifyArguments
        if ($LASTEXITCODE -ne 0) {
            throw "signtool 无法验证签名或必需的时间戳：$resolved"
        }
        $signature = Get-AuthenticodeSignature -LiteralPath $resolved
        if ($signature.Status.ToString() -ne "Valid" -or -not $signature.SignerCertificate) {
            throw "Windows Authenticode 状态不是 Valid：$resolved ($($signature.Status))"
        }
        $actualSha256 = [Convert]::ToHexString(
            [System.Security.Cryptography.SHA256]::HashData($signature.SignerCertificate.RawData)
        ).ToLowerInvariant()
        if ($actualSha256 -ne $certificateSha256) {
            throw "签名后实际证书身份发生变化：$resolved"
        }
        Write-Output "MOBIBOT_WINDOWS_SIGNED=$resolved"
        Write-Output "MOBIBOT_WINDOWS_SIGNER_SHA256=$actualSha256"
    }
}
finally {
    $certificate.Dispose()
}
