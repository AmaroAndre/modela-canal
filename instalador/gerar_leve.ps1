# ATUALIZACAO LEVE do Modela Canal: so app\*.py + tela num .zip pequeno (pre-release no GitHub).
# Mudou biblioteca ou o Iniciar_Modela.pyw -> usar gerar_instalador.ps1.
# Uso:  .\gerar_leve.ps1 -Versao 1.0.1 [-Publicar]
param([Parameter(Mandatory)][string]$Versao, [switch]$Publicar)
$ErrorActionPreference = "Stop"
$R = "C:\agente-video\Modela_Canal"
Set-Location $R
$base = (Get-Content "$R\instalador\ultima_completa.txt" -Raw).Trim()   # versao completa que tem o recurso "leve"
Set-Content -Path "$R\versao.txt" -Value $Versao -Encoding ascii -NoNewline

# 0) confere a tela e o codigo antes de publicar
$h = Get-Content "$R\app\web\index.html" -Raw -Encoding UTF8
$i = $h.IndexOf("<script>"); $j = $h.LastIndexOf("</script>")
[IO.File]::WriteAllText("$env:TEMP\mc_check.js", $h.Substring($i + 8, $j - $i - 8))
node --check "$env:TEMP\mc_check.js"
if ($LASTEXITCODE -ne 0) { throw "a pagina tem erro de codigo: nao publiquei" }
python -c "import ast,glob;[ast.parse(open(f,encoding='utf-8').read(),f) for f in glob.glob(r'$R\app\*.py')];print('codigo ok')"
if ($LASTEXITCODE -ne 0) { throw "o codigo tem erro: nao publiquei" }
python "$R\Iniciar_Modela.pyw" --autoteste
Get-Content "$env:LOCALAPPDATA\ModelaCanal\modela.log" -Tail 1

# 1) monta o pacote leve
$t = "$R\build_tmp\leve\$Versao"
if (Test-Path $t) { Remove-Item $t -Recurse -Force }
New-Item -ItemType Directory -Force "$t\web" | Out-Null
Copy-Item "$R\app\*.py" $t
Copy-Item "$R\app\web\*" "$t\web"
Set-Content -Path "$t\versao.txt" -Value $Versao -Encoding ascii -NoNewline
@{ versao = $Versao; base = $base; feito = (Get-Date -Format "dd/MM/yyyy HH:mm") } | ConvertTo-Json | Set-Content "$t\leve.json" -Encoding ascii
$zip = "$R\build_tmp\leve\ModelaCanal-leve.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path "$t\*" -DestinationPath $zip
"pacote leve: {0:N0} KB (base {1})" -f ((Get-Item $zip).Length / 1KB), $base

# 2) publica como pre-release (o link do instalador completo continua apontando para a ultima versao COMPLETA)
if ($Publicar) {
  $gh = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\GitHub.cli_Microsoft.Winget.Source_8wekyb3d8bbwe\bin\gh.exe"
  & $gh release create "v$Versao" $zip --repo AmaroAndre/modela-canal --prerelease --title "Modela Canal $Versao (leve)" --notes "Atualizacao leve $Versao (base $base)"
}
