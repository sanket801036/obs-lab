<#
.SYNOPSIS
    Generate the self-signed TLS certificate nginx needs.

.DESCRIPTION
    Certificates and private keys are not in git -- a key in a repository is a
    key you have to treat as compromised. Run this once after cloning.

    Uses New-SelfSignedCertificate, so no openssl install is required, then
    exports the key and certificate as the PEM files nginx expects.

.EXAMPLE
    .\scripts\powershell\Make-Certs.ps1
#>
[CmdletBinding()]
param(
    [string] $CertDir = (Join-Path $PSScriptRoot '..\..\infra\nginx\certs'),
    [int]    $Days    = 825
)

$ErrorActionPreference = 'Stop'
$CertDir = (New-Item -ItemType Directory -Force -Path $CertDir).FullName
$crtPath = Join-Path $CertDir 'obslab.crt'
$keyPath = Join-Path $CertDir 'obslab.key'

if (Test-Path $crtPath) {
    Write-Host "Certificate already exists at $crtPath"
    return
}

Write-Host 'Generating a self-signed certificate for obslab.local, localhost, 127.0.0.1'

$cert = New-SelfSignedCertificate `
    -Subject 'CN=obslab.local, O=obs-lab, L=Pune, S=Maharashtra, C=IN' `
    -DnsName 'obslab.local', 'localhost', '127.0.0.1' `
    -KeyAlgorithm RSA -KeyLength 2048 `
    -KeyExportPolicy Exportable `
    -NotAfter (Get-Date).AddDays($Days) `
    -CertStoreLocation 'Cert:\CurrentUser\My' `
    -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.1')

try {
    # certificate -> PEM
    $der = [Convert]::ToBase64String($cert.RawData, 'InsertLineBreaks')
    @('-----BEGIN CERTIFICATE-----', $der, '-----END CERTIFICATE-----') |
        Set-Content -Path $crtPath -Encoding ascii

    # private key -> PKCS#8 PEM (what nginx reads)
    $rsa = [System.Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($cert)
    $pkcs8 = [Convert]::ToBase64String($rsa.ExportPkcs8PrivateKey(), 'InsertLineBreaks')
    @('-----BEGIN PRIVATE KEY-----', $pkcs8, '-----END PRIVATE KEY-----') |
        Set-Content -Path $keyPath -Encoding ascii
}
finally {
    # the store copy is not needed once the PEM files exist
    Remove-Item -Path "Cert:\CurrentUser\My\$($cert.Thumbprint)" -Force -ErrorAction SilentlyContinue
}

Write-Host "Created $crtPath"
Write-Host "Created $keyPath"
Write-Host ''
Write-Host 'The certificate is self-signed, so curl needs -k and the browser will warn.'
