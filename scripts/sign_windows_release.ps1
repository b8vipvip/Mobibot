[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string[]]$Path,
    [string]$CertificatePath = $env:MOBIBOT_WINDOWS_SIGNING_CERTIFICATE_PATH,
    [string]$CertificatePassword = $env:MOBIBOT_WINDOWS_SIGNING_CERTIFICATE_PASSWORD,
    [string]$ExpectedCertificateSha256 = $env:MOBIBOT_WINDOWS_EXPECTED_CERTIFICATE_SHA256,
    [string]$TimestampUrl = $env:MOBIBOT_WINDOWS_TIMESTAMP_URL,
    [switch]$RequireSignature,
    [switch]$RequireTimestamp,
    [switch]$AllowUntrustedTestCertificate
)

$ErrorActionPreference = "Stop"

function Invoke-SignTool {
    param(
        [Parameter(Mandatory = $true)][string]$Executable,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [Parameter(Mandatory = $true)][string]$Operation,
        [int]$TimeoutSeconds = 120
    )
    $startInfo = [System.Diagnostics.ProcessStartInfo]::new()
    $startInfo.FileName = $Executable
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true
    foreach ($argument in $Arguments) {
        [void]$startInfo.ArgumentList.Add($argument)
    }
    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $startInfo
    try {
        if (-not $process.Start()) {
            throw "无法启动 signtool：$Operation"
        }
        $stdoutTask = $process.StandardOutput.ReadToEndAsync()
        $stderrTask = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
            try { $process.Kill($true) } catch { }
            throw "signtool 超过 $TimeoutSeconds 秒仍未结束，已终止：$Operation"
        }
        $stdout = $stdoutTask.GetAwaiter().GetResult()
        $stderr = $stderrTask.GetAwaiter().GetResult()
        if (-not [string]::IsNullOrWhiteSpace($stdout)) { Write-Output $stdout.TrimEnd() }
        if (-not [string]::IsNullOrWhiteSpace($stderr)) { Write-Output $stderr.TrimEnd() }
        if ($process.ExitCode -ne 0) {
            throw "signtool 执行失败（exit=$($process.ExitCode)）：$Operation"
        }
    }
    finally {
        $process.Dispose()
    }
}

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
if ($AllowUntrustedTestCertificate -and $RequireTimestamp) {
    throw "CI 自签测试证书不能用于要求 RFC 3161 时间戳的正式签名"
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

Write-Output "SIGNER_STAGE=load-certificate"
$certificate = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new(
    $CertificatePath,
    $CertificatePassword,
    [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet
)
try {
    if (-not $certificate.HasPrivateKey) {
        throw "Windows 发布证书缺少私钥"
    }
    $nowUtc = [DateTime]::UtcNow
    if ($certificate.NotBefore.ToUniversalTime() -gt $nowUtc -or
        $certificate.NotAfter.ToUniversalTime() -lt $nowUtc) {
        throw "Windows 发布证书当前不在有效期内"
    }
    $codeSigningOid = "1.3.6.1.5.5.7.3.3"
    $ekuExtension = $certificate.Extensions |
        Where-Object { $_ -is [System.Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension] } |
        Select-Object -First 1
    if (-not $ekuExtension -or -not ($ekuExtension.EnhancedKeyUsages |
        Where-Object { $_.Value -eq $codeSigningOid })) {
        throw "Windows 发布证书缺少 Code Signing EKU"
    }
    $certificateSha256 = [Convert]::ToHexString(
        [System.Security.Cryptography.SHA256]::HashData($certificate.RawData)
    ).ToLowerInvariant()
    if ($certificateSha256 -ne $ExpectedCertificateSha256.ToLowerInvariant()) {
        throw "PFX 内证书身份与独立预期 SHA-256 不一致"
    }

    Write-Output "SIGNER_STAGE=locate-signtool"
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

    Write-Output "SIGNER_STAGE=begin-targets"
    foreach ($target in $Path) {
        Write-Output "SIGNER_STAGE=target:$target"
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
        Write-Output "SIGNER_STAGE=sign:$resolved"
        Invoke-SignTool -Executable $signTool.FullName -Arguments $signArguments -Operation "sign $resolved"
        Write-Output "SIGNER_STAGE=sign-complete:$resolved"

        Write-Output "SIGNER_STAGE=authenticode-status:$resolved"
        $signature = Get-AuthenticodeSignature -LiteralPath $resolved
        if (-not $signature.SignerCertificate) {
            throw "Windows Authenticode 缺少签名证书：$resolved ($($signature.Status))"
        }
        $signatureStatus = $signature.Status.ToString()
        $signatureStatusMessage = [string]$signature.StatusMessage
        Write-Output "SIGNER_STAGE=authenticode-status-value:$signatureStatus"
        Write-Output "SIGNER_STAGE=authenticode-status-message:$signatureStatusMessage"
        if ($AllowUntrustedTestCertificate) {
            # Windows trust providers may report an untrusted self-signed test root as
            # UnknownError instead of NotTrusted. Accept only that exact chain-trust
            # diagnostic; signer identity and signature presence are still checked below.
            $isExpectedUntrustedRoot = $signatureStatus -eq "UnknownError" -and
                $signatureStatusMessage -match "A certificate chain processed, but terminated in a root certificate which is not trusted by the trust provider\\."
            if ($signatureStatus -ne "NotTrusted" -and -not $isExpectedUntrustedRoot) {
                throw "CI 自签测试证书验签状态异常：$signatureStatus；$signatureStatusMessage：$resolved"
            }
        } elseif ($signatureStatus -ne "Valid") {
            throw "Windows Authenticode 状态不是 Valid：$resolved ($signatureStatus)"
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
