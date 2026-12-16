# Gera o instalador COMPLETO do Modela Canal e (opcional) publica no GitHub.
# Uso:  .\gerar_instalador.ps1 -Versao 1.0.0 [-Publicar]
param([Parameter(Mandatory)][string]$Versao, [switch]$Publicar)
$ErrorActionPreference = "Continue"
$R = "C:\agente-video\Modela_Canal"
Set-Location $R
Set-Content -Path "$R\versao.txt" -Value $Versao -Encoding ascii -NoNewline

# 0) confere a tela antes
$h = Get-Content "$R\app\web\index.html" -Raw -Encoding UTF8
$i = $h.IndexOf("<script>"); $j = $h.LastIndexOf("</script>")
[IO.File]::WriteAllText("$env:TEMP\mc_check.js", $h.Substring($i + 8, $j - $i - 8))
node --check "$env:TEMP\mc_check.js"
if ($LASTEXITCODE -ne 0) { throw "a pagina tem erro de codigo: nao gerei" }

# 1) empacota (sem precisar de Python no PC de quem instala)
# todos os modulos do app entram na analise, para nenhuma biblioteca que eles usam ficar de fora (erro "No module named 'wave'", 09/12/2026)
$todos = Get-ChildItem "$R\app\*.py" | ForEach-Object { "--hidden-import"; $_.BaseName }
python -m PyInstaller --noconfirm --windowed --onedir --name ModelaCanal `
  --icon "$R\recursos\modela.ico" --paths "$R\app" `
  --add-data "$R\app\web;web" --add-data "$R\versao.txt;." --add-data "$R\app\cliente_google.json;." `
  $todos `
  --hidden-import win32com.propsys.propsys --hidden-import win32gui `
  --exclude-module torch --exclude-module tkinter --exclude-module matplotlib --exclude-module IPython --exclude-module librosa `
  --distpath build_tmp/dist --workpath build_tmp/work --specpath build_tmp Iniciar_Modela.pyw
if ($LASTEXITCODE -ne 0) { throw "falhou ao empacotar" }

# 2) autoteste do programa empacotado
& "$R\build_tmp\dist\ModelaCanal\ModelaCanal.exe" --autoteste | Out-Null
Start-Sleep 2
Get-Content "$env:LOCALAPPDATA\ModelaCanal\modela.log" -Tail 1

# 3) instalador
$pasta = "$R\build_tmp\saida\$Versao"
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" /Q "/DVersao=$Versao" "/O$pasta" "/FModelaCanal-Setup" "$R\instalador\ModelaCanal.iss"
if ($LASTEXITCODE -ne 0) { throw "falhou ao gerar o instalador" }
Set-Content -Path "$R\instalador\ultima_completa.txt" -Value $Versao -Encoding ascii -NoNewline
"instalador: $pasta\ModelaCanal-Setup.exe"

# 4) publica (so com OK do usuario)
if ($Publicar) {
  $gh = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\GitHub.cli_Microsoft.Winget.Source_8wekyb3d8bbwe\bin\gh.exe"
  & $gh release create "v$Versao" "$pasta\ModelaCanal-Setup.exe" --repo AmaroAndre/modela-canal --title "Modela Canal $Versao" --notes "Versao $Versao"
}
