# Gera o pacote leve e poe no lugar do instalador, conferindo a versao de DENTRO do zip. Nao instala nem publica.
param([Parameter(Mandatory)][string]$Versao)
$ErrorActionPreference = "Stop"
$R = Split-Path $PSScriptRoot
& "$PSScriptRoot\gerar_leve.ps1" -Versao $Versao
foreach ($d in @($PSScriptRoot, $R)) {
  Copy-Item "$R\build_tmp\leve\ModelaCanal-leve.zip" "$d\leve_atual.zip" -Force
  Set-Content "$d\versao_leve.txt" $Versao -Encoding ascii -NoNewline
}
Add-Type -A System.IO.Compression.FileSystem
$z = [IO.Compression.ZipFile]::OpenRead("$PSScriptRoot\leve_atual.zip")
$s = New-Object IO.StreamReader(($z.Entries | Where-Object { $_.FullName -eq "versao.txt" }).Open())
$v = $s.ReadToEnd().Trim(); $z.Dispose()
if ($v -ne $Versao) { throw "o pacote copiado e da versao $v, nao $Versao" }
"PACOTE CONFERIDO: $v"
