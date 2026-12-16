; Instalador do Modela Canal (Inno Setup 6)
#define Nome "Modela Canal"
#ifndef Versao
  #define Versao "1.0.0"
#endif
#define Exe "ModelaCanal.exe"

[Setup]
AppId={{3B7F1C92-4D2E-4A8B-9C61-MODELACANAL1}
AppName={#Nome}
AppVersion={#Versao}
AppPublisher=AmaroAndre
AppPublisherURL=https://github.com/AmaroAndre/modela-canal
DefaultDirName={localappdata}\Programs\ModelaCanal
DefaultGroupName={#Nome}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\build_tmp\saida
OutputBaseFilename=ModelaCanal-Setup-{#Versao}
SetupIconFile=..\recursos\modela.ico
UninstallDisplayIcon={app}\{#Exe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar ícone na Área de Trabalho"; GroupDescription: "Atalhos:"

[Files]
Source: "..\build_tmp\dist\ModelaCanal\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#Nome}"; Filename: "{app}\{#Exe}"; AppUserModelID: "AmaroAndre.ModelaCanal.M"
Name: "{group}\Desinstalar {#Nome}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#Nome}"; Filename: "{app}\{#Exe}"; Tasks: desktopicon; AppUserModelID: "AmaroAndre.ModelaCanal.M"

[Run]
Filename: "{app}\{#Exe}"; Description: "Abrir o {#Nome} agora"; Flags: nowait postinstall

; Os dados de cada pessoa ficam em %LOCALAPPDATA%\ModelaCanal e NAO sao apagados ao desinstalar.

[Code]
// Fecha o Modela Canal (e a janela dele) antes de instalar por cima, para nao dar "Acesso negado"
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  R: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM ModelaCanal.exe /T', '', SW_HIDE, ewWaitUntilTerminated, R);
  Exec('powershell.exe', '-NoProfile -Command "Get-CimInstance Win32_Process -Filter ''Name=''''msedge.exe'''''' | Where-Object { $_.CommandLine -like ''*ModelaCanal\janela*'' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"', '', SW_HIDE, ewWaitUntilTerminated, R);
  Sleep(1500);
  Result := '';
end;

// Ao desinstalar: pergunta se apaga tambem os dados da pessoa
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    if MsgBox('Deseja apagar também as contas Google conectadas e as configurações do PC? (As pastas dos canais em Documentos\Canais NUNCA são apagadas.)' + #13#10 + #13#10 + 'Sim = apaga (ao instalar de novo, conecta as contas de novo).' + #13#10 + 'Não = guarda para quando instalar de novo.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{localappdata}\ModelaCanal'), True, True, True);
end;
