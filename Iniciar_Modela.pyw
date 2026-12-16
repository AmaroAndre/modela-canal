"""Abre o Modela Canal numa janela propria (Edge em modo aplicativo).
Fechou a janela -> o programa termina."""
import os
import shutil
import subprocess
import sys
import time

CONGELADO = getattr(sys, "frozen", False)
AQUI = os.path.dirname(sys.executable if CONGELADO else os.path.abspath(__file__))
DADOS = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ModelaCanal")

os.makedirs(DADOS, exist_ok=True)

# sem tela de texto: tudo que o programa escreveria vai para um arquivo de registro
_log = open(os.path.join(DADOS, "modela.log"), "a", encoding="utf-8", buffering=1)
sys.stdout = sys.stderr = _log
print("---- inicio", time.strftime("%d/%m/%Y %H:%M:%S"))
if not CONGELADO:
    sys.path.insert(0, os.path.join(AQUI, "app"))


# ---------- ATUALIZACAO LEVE (1.0.23) ----------
# Mudanca so de codigo/tela chega como um .zip pequeno (pasta DADOS/leve/<versao>), sem reinstalar os 370 MB.
# O programa instalado continua o mesmo; os arquivos do Modela (app/*.py e a tela) passam a vir da pasta leve.
LEVE = os.path.join(DADOS, "leve")


def _v(t):
    import re
    return tuple(int(x) for x in re.findall(r"\d+", t or "")[:3]) or (0,)


def aplicar_leve():
    if not CONGELADO:
        return None
    try:
        import json
        atual = open(os.path.join(LEVE, "atual.txt"), encoding="utf-8").read().strip()
        pasta = os.path.join(LEVE, atual)
        info = json.load(open(os.path.join(pasta, "leve.json"), encoding="utf-8"))
        base = open(os.path.join(sys._MEIPASS, "versao.txt"), encoding="utf-8").read().strip()
        # instalou uma versao completa mais nova, ou a leve pede uma base mais nova: ignora a leve
        if _v(info["versao"]) <= _v(base) or _v(base) < _v(info.get("base", "0")):
            return None
        import importlib.abc
        import importlib.util
        nomes = {f[:-3] for f in os.listdir(pasta) if f.endswith(".py")}

        class Leve(importlib.abc.MetaPathFinder):
            def find_spec(self, nome, path=None, alvo=None):
                if nome in nomes:
                    return importlib.util.spec_from_file_location(nome, os.path.join(pasta, nome + ".py"))
                return None
        sys.meta_path.insert(0, Leve())
        print("atualizacao leve:", info["versao"], "sobre a base", base)
        return info["versao"]
    except Exception as e:
        if not isinstance(e, FileNotFoundError):
            print("leve ignorada:", e)
        return None


LEVE_ATIVA = aplicar_leve()
try:
    import servidor  # noqa: E402
except Exception:
    if not LEVE_ATIVA:
        raise
    # a atualizacao leve quebrou: volta para o programa instalado e abre de novo
    import traceback
    traceback.print_exc()
    try:
        os.remove(os.path.join(LEVE, "atual.txt"))
    except OSError:
        pass
    subprocess.Popen([sys.executable])
    sys.exit(1)
servidor.PERFIL_JANELA = os.path.join(DADOS, "janela")

if "--autoteste" in sys.argv:
    # confere se todas as pecas abrem no programa instalado (sem abrir janela)
    import canais, inicio, cofre  # noqa: E401
    import camadas, conferencia, editor, enquadrar, montar_video, producao, capa_robo, wave, cv2  # noqa: E401  (todas as pecas)
    print("AUTOTESTE OK", "versao", servidor.VERSAO, "leve" if LEVE_ATIVA else "completa",
          "cliente:", servidor.google_conta.cliente_pronto(), "web:", os.path.exists(os.path.join(servidor.WEB, "index.html")),
          "canais:", canais.BASE)
    sys.exit(0)

srv = servidor.iniciar()
url = f"http://127.0.0.1:{srv.server_address[1]}/"

edge = None
for c in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
          r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
    if os.path.exists(c):
        edge = c
        break

def separar_da_barra():
    """Da a janela uma identidade propria no Windows: icone do Modela na barra de tarefas
    (e nao o do Edge); fixar na barra e clicar abre o Modela, nao o Edge."""
    try:
        import win32gui
        from win32com.propsys import propsys, pscon
        exe = sys.executable if CONGELADO else os.path.join(AQUI, "recursos", "modela.ico")

        def cada(h, _):
            if win32gui.GetClassName(h) == "Chrome_WidgetWin_1" and win32gui.GetWindowText(h).startswith(("Modela Canal", "YouTube Model")):
                ps = propsys.SHGetPropertyStoreForWindow(h, propsys.IID_IPropertyStore)
                ps.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType("AmaroAndre.ModelaCanal.M"))
                ps.SetValue(pscon.PKEY_AppUserModel_RelaunchIconResource, propsys.PROPVARIANTType(exe + ",0"))
                ps.SetValue(pscon.PKEY_AppUserModel_RelaunchDisplayNameResource, propsys.PROPVARIANTType("Modela Canal"))
                if CONGELADO:
                    ps.SetValue(pscon.PKEY_AppUserModel_RelaunchCommand, propsys.PROPVARIANTType(f'"{sys.executable}"'))
                ps.Commit()
            return True
        win32gui.EnumWindows(cada, None)
    except Exception as e:
        print("barra:", e)


perfil_janela = os.path.join(DADOS, "janela")
SEM_JANELA = 0x08000000
if edge:
    subprocess.Popen([edge, f"--app={url}", f"--user-data-dir={perfil_janela}",
                      "--window-size=1400,900", "--no-first-run", "--disable-features=Translate"])
    time.sleep(4)
    separar_da_barra()
    n = 0
    # espera enquanto a janela do Modela existir
    while True:
        n += 1
        if n % 3 == 0:
            separar_da_barra()
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            f"(Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | "
                            f"Where-Object {{ $_.CommandLine -like '*{perfil_janela}*' }}).Count"],
                           capture_output=True, text=True, creationflags=SEM_JANELA)
        if (r.stdout.strip() or "0") == "0":
            break
        time.sleep(3)
else:
    import webbrowser
    webbrowser.open(url)
    while True:
        time.sleep(3600)
srv.shutdown()
