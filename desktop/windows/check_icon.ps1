$ErrorActionPreference = 'Stop'
$path = Join-Path $PSScriptRoot 'RetailLink.ico'
$expected = '8ec24664d2f69f78d3a860eea68a5ab2c37b6355f53c5fe7ae803db97ecdb314'
$iconFile = Get-Item -LiteralPath $path
if ($iconFile.Length -gt 314572800) { throw 'Icon exceeds the maximum allowed size.' }
if ((Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected) { throw 'A02 ICO 哈希不符' }
$bytes = [System.IO.File]::ReadAllBytes($iconFile.FullName)
$count = [BitConverter]::ToUInt16($bytes, 4)
if ($count -ne 7) { throw 'A02 ICO 必须包含 7 帧' }
$sizes = for ($i = 0; $i -lt $count; $i++) { $w = $bytes[6 + $i * 16]; if ($w -eq 0) { 256 } else { $w } }
if (($sizes -join ',') -ne '16,24,32,48,64,128,256') { throw 'A02 ICO 尺寸帧不符' }
Write-Output 'A02 icon OK'
