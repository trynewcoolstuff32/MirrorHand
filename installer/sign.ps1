# SPDX-License-Identifier: FSL-1.1-MIT
<#
The key for updates and the signatures made with it. Only the owner of MirrorHand needs this, see docs/RELEASE.md.

    sign.ps1 new               makes a key and prints the public part, for KEY in mirrorhand/update.py
    sign.ps1 sign <setup.exe>  writes MirrorHand-Setup.sig next to it
    sign.ps1 backup <file>     writes the key into a file that anybody can read: only for a safe place
    sign.ps1 restore <file>    takes it from there

The key lies in the folder that the environment variable MIRRORHAND_RELEASE names. Windows encrypts it for this user on this PC.
#>
param([Parameter(Mandatory)][ValidateSet('new', 'sign', 'backup', 'restore')][string]$What, [string]$File)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$folder = $env:MIRRORHAND_RELEASE
if (-not $folder) { throw 'Set MIRRORHAND_RELEASE to the folder with the key first.' }
$place = "$folder\update.key"
$rsa = New-Object System.Security.Cryptography.RSACng 3072

function Save-Key {
    if (Test-Path -LiteralPath $place) { throw "There is a key already: $place. Whoever has MirrorHand only trusts that one." }
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
    $secret = [Text.Encoding]::UTF8.GetBytes($rsa.ToXmlString($true))
    [IO.File]::WriteAllBytes($place, [Security.Cryptography.ProtectedData]::Protect($secret, $null, 'CurrentUser'))
    [Convert]::ToBase64String($rsa.ExportParameters($false).Modulus)
}

function Read-Key {
    $secret = [Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($place), $null, 'CurrentUser')
    $rsa.FromXmlString([Text.Encoding]::UTF8.GetString($secret))
}

switch ($What) {
    'new' { Save-Key }
    'restore' {
        $rsa.FromXmlString([IO.File]::ReadAllText($File))
        Save-Key
    }
    'backup' {
        Read-Key
        [IO.File]::WriteAllText($File, $rsa.ToXmlString($true))
    }
    'sign' {
        $setup = Get-Item -LiteralPath $File
        if ($setup.Name -notmatch '^MirrorHand-Setup-(\d+\.\d+\.\d+)\.exe$') { throw 'The name has to be MirrorHand-Setup-<version>.exe' }
        $line = "MirrorHand $($Matches[1]) $($setup.Length) $((Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash.ToLower())"
        Read-Key
        $signature = $rsa.SignData([Text.Encoding]::ASCII.GetBytes($line), 'SHA256', [Security.Cryptography.RSASignaturePadding]::Pkcs1)
        [IO.File]::WriteAllText("$($setup.DirectoryName)\MirrorHand-Setup.sig", "$line`n$([Convert]::ToBase64String($signature))`n")
    }
}
