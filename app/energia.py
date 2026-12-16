"""Ligar e desligar o PC automaticamente (plano 4.14, pedido do usuario em 05/12/2026).

Duas chaves em Configuracoes -> Do PC. Sao o jeito de LIGAR ou PARAR a autonomia do app:
- Ligar PC automaticamente: o app cria uma tarefa agendada do Windows que ACORDA o PC (suspensao/hibernacao) nos
  dias e na hora escolhidos e abre o Modela Canal com "--acordado". Desligar a chave APAGA a tarefa.
- Desligar PC automaticamente: depois que o automatico rodou, 5 min sem atividade (terminou, erro, pausa ou travou)
  = pergunta SIM/NAO por 1 min e hiberna (ver vigiar). Desligada, o app deixa o PC ligado.
- 1.0.61 (05/12/2026, usuario: o app nao pode exigir peca nova): no fim, HIBERNA em vez de desligar; a tarefa tambem
  roda ao entrar no Windows, entao com o PC desligado de vez o app abre quando a pessoa liga o PC (dia marcado,
  depois da hora, 1 vez por dia). PC do usuario (Gigabyte A88X): o Windows arma o despertador, mas a placa nao acorda.
Padrao de fabrica: as duas desligadas. Toda mudanca vai para o registro do PC.

1.0.59 (05/12/2026): cada chave e independente e so muda com o clique do usuario. As mudancas entram numa fila
(uma de cada vez, na ordem dos cliques); a conferencia do Windows le a configuracao DEPOIS de perguntar ao Windows
(nunca devolve um valor velho); "Salvar dias e hora" so grava dias e hora (e troca a tarefa se a chave ja estiver
ligada), sem mexer em nenhuma chave. Cada resposta leva o numero da mudanca ("mudanca") para a tela descartar
resposta velha.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

import canais

TAREFA = "ModelaCanal_LigarPC"
SEM_JANELA = 0x08000000
DIAS = {"seg": "Monday", "ter": "Tuesday", "qua": "Wednesday", "qui": "Thursday", "sex": "Friday",
        "sab": "Saturday", "dom": "Sunday"}
NOMES = {"seg": "seg", "ter": "ter", "qua": "qua", "qui": "qui", "sex": "sex", "sab": "sáb", "dom": "dom"}
REGISTRO = os.path.join(os.path.dirname(canais.PC), "registro_pc.json")


def acordado_pelo_app():
    """True quando o app foi aberto pela tarefa de ligar o PC (a automacao usa isto para comecar sozinha)."""
    return "--acordado" in sys.argv


def _ps(script, timeout=40):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, text=True, timeout=timeout, creationflags=SEM_JANELA)
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def _q(t):
    return "'" + str(t).replace("'", "''") + "'"


def comando_abrir():
    """O que a tarefa executa para abrir o app: o programa instalado, ou o Python com o iniciador (desenvolvimento)."""
    if getattr(sys, "frozen", False):
        return sys.executable, "--acordado"
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    ini = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Iniciar_Modela.pyw")
    return (w if os.path.exists(w) else exe), f'"{ini}" --acordado'


def _validar(hora, dias):
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hora or ""):
        raise ValueError("Hora inválida. Use HH:MM, por exemplo 08:00.")
    dias = [d for d in DIAS if d in (dias or [])]
    if not dias:
        raise ValueError("Marque pelo menos um dia para o PC ligar.")
    return hora, dias


def script_criar(hora, dias):
    """Script do PowerShell que cria (ou troca) a tarefa. Separado para poder testar sem registrar.
    Dois gatilhos (1.0.61): no horario (acorda o PC hibernado/suspenso, se a placa-mae deixar) e ao entrar no
    Windows (PC que estava desligado de vez). O app decide se abre mesmo (abrir_agora)."""
    exe, args = comando_abrir()
    return (f"$a = New-ScheduledTaskAction -Execute {_q(exe)} -Argument {_q(args)}; "
            f"$t1 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek {','.join(DIAS[d] for d in dias)} -At {_q(hora)}; "
            "$t2 = New-ScheduledTaskTrigger -AtLogOn -User ([Security.Principal.WindowsIdentity]::GetCurrent().Name); "
            "$t = @($t1, $t2); "
            "$s = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries "
            "-DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 0) -MultipleInstances IgnoreNew; "
            "$p = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) "
            "-LogonType Interactive -RunLevel Limited; ")


def _registrar(o_que):
    try:
        d = json.load(open(REGISTRO, encoding="utf-8"))
    except Exception:
        d = []
    d.append({"quando": time.strftime("%d/%m/%Y %H:%M"), "quem": "🙂 Você", "o_que": o_que})
    canais.gravar_json(REGISTRO, d[-500:])


_FILA = threading.RLock()  # mudancas das chaves: uma de cada vez, na ordem
_MUD = [0]                  # numero da ultima mudanca (a tela descarta resposta com numero menor)
_WIN = {}  # ultima conferencia da tarefa no Windows (o PowerShell demora alguns segundos para abrir)


def estado(conferir=False):
    """Configuracao salva + o que o Windows tem de verdade (a tarefa existe? proxima vez que liga).
    conferir=False responde na hora com a ultima conferencia guardada; a tela pede conferir=True logo depois.
    A configuracao e lida no FIM (depois do Windows responder), para nunca devolver um valor de antes de um clique."""
    if not conferir:
        pc = canais.config_pc()
        if _WIN:
            return _montar(pc, _WIN.get("existe"), _WIN.get("proxima", ""), False)
        return _montar(pc, None, "", True)
    antes = _MUD[0]
    cod, out, _ = _ps(f"$t = Get-ScheduledTask -TaskName {_q(TAREFA)} -ErrorAction SilentlyContinue; "
                      f"if ($t) {{ $i = Get-ScheduledTaskInfo -TaskName {_q(TAREFA)}; "
                      "'SIM|' + $t.State + '|' + ($(if ($i.NextRunTime) { $i.NextRunTime.ToString('dd/MM/yyyy HH:mm') } else { '' })) } "
                      "else { 'NAO' }")
    with _FILA:  # se uma mudanca terminou enquanto o Windows respondia, le a configuracao ja com ela
        if _MUD[0] != antes:  # a tarefa mudou no meio da pergunta: a resposta do Windows ja e velha
            return _montar(canais.config_pc(), None, "", True)
        if cod != 0:  # o Windows nao respondeu: nao inventa aviso, so mostra o que esta salvo
            return _montar(canais.config_pc(), None, "", False)
        partes = out.split("|")
        existe = partes[0] == "SIM"
        proxima = partes[2] if existe and len(partes) > 2 else ""
        _WIN.update(existe=existe, proxima=proxima)
        return _montar(canais.config_pc(), existe, proxima, False)


def _montar(pc, existe, proxima, conferindo):
    lig = pc.get("ligar_pc") or {}
    aviso = ""
    if existe is None:
        pass
    elif lig.get("ativo") and not existe:
        aviso = "A chave está ligada, mas a tarefa do Windows não existe. Desligue e ligue de novo."
    elif not lig.get("ativo") and existe:
        aviso = "A chave está desligada, mas ainda há uma tarefa do Windows. Ligue e desligue de novo para apagar."
    return {"ligar_pc": lig, "desligar_no_fim": bool(pc.get("desligar_no_fim")), "tarefa_existe": existe,
            "proxima": proxima, "aviso": aviso, "conferindo": conferindo, "acordado": acordado_pelo_app(),
            "dias_nomes": NOMES, "autonomia": bool(lig.get("ativo")) or bool(pc.get("desligar_no_fim")),
            "mudanca": _MUD[0]}


def _criar_tarefa(hora, dias):
    cod, _, err = _ps(script_criar(hora, dias) +
                      f"Register-ScheduledTask -TaskName {_q(TAREFA)} -Action $a -Trigger $t -Settings $s -Principal $p "
                      "-Description 'Modela Canal: acorda o PC e abre o app (Configurações → Ligar PC automaticamente)' "
                      "-Force | Out-Null")
    if cod != 0:
        raise ValueError("O Windows não deixou criar a tarefa de ligar o PC: " + (err.splitlines() or ["erro"])[0])


def ligar_pc(ativo, hora=None, dias=None):
    """So a chave "Ligar PC automaticamente". Nunca mexe na chave "Desligar PC"."""
    with _FILA:
        lig = dict(canais.config_pc().get("ligar_pc") or {})
        hora = hora or lig.get("hora") or "08:00"
        dias = dias if dias is not None else lig.get("dias")
        _WIN.clear()
        if ativo:
            hora, dias = _validar(hora, dias)
            _criar_tarefa(hora, dias)
            _registrar(f"⏻ Ligar PC automaticamente: LIGADO ({', '.join(NOMES[d] for d in dias)} às {hora})")
        else:
            _ps(f"Unregister-ScheduledTask -TaskName {_q(TAREFA)} -Confirm:$false -ErrorAction SilentlyContinue")
            _registrar("⏻ Ligar PC automaticamente: DESLIGADO (tarefa do Windows apagada)")
        canais.gravar_config_pc({"ligar_pc": {"ativo": bool(ativo), "hora": hora, "dias": list(dias or [])},
                                 "versao_tarefa": VERSAO_TAREFA})
        _MUD[0] += 1
        return estado()  # responde na hora; a tela confere o Windows logo depois


def salvar_horario(hora, dias):
    """Botao "Salvar dias e hora": grava so os dias e a hora. A chave fica como esta: ligada, a tarefa do Windows
    e trocada para o horario novo; desligada, nada e criado."""
    with _FILA:
        hora, dias = _validar(hora, dias)
        lig = dict(canais.config_pc().get("ligar_pc") or {})
        ativo = bool(lig.get("ativo"))
        if ativo:
            _WIN.clear()
            _criar_tarefa(hora, dias)
        canais.gravar_config_pc({"ligar_pc": {"ativo": ativo, "hora": hora, "dias": list(dias)},
                                 **({"versao_tarefa": VERSAO_TAREFA} if ativo else {})})
        _registrar(f"⏻ Dias e hora salvos: {', '.join(NOMES[d] for d in dias)} às {hora}"
                   + (" (tarefa do Windows atualizada)" if ativo else " (a chave continua desligada)"))
        _MUD[0] += 1
        return estado()


def desligar_pc(ativo):
    """So a chave "Desligar PC automaticamente". Nunca mexe na chave "Ligar PC"."""
    with _FILA:
        canais.gravar_config_pc({"desligar_no_fim": bool(ativo)})
        _registrar(f"🔌 Desligar PC automaticamente: {'LIGADO' if ativo else 'DESLIGADO'}")
        _MUD[0] += 1
        return estado()


def parar_autonomia():
    """Desliga as duas chaves de uma vez (botao ⏹ Parar a autonomia, com confirmacao)."""
    with _FILA:
        ligar_pc(False)
        return desligar_pc(False)


VERSAO_TAREFA = 2  # 2 = horario + ao entrar no Windows (1.0.61)


def atualizar_tarefa_antiga():
    """Chave ja ligada com a tarefa de antes da 1.0.61 (so horario): refaz igual, com o gatilho novo. Nao muda a chave."""
    try:
        with _FILA:
            pc = canais.config_pc()
            lig = pc.get("ligar_pc") or {}
            if not lig.get("ativo") or (pc.get("versao_tarefa") or 1) >= VERSAO_TAREFA:
                return False
            hora, dias = _validar(lig.get("hora"), lig.get("dias"))
            _criar_tarefa(hora, dias)
            canais.gravar_config_pc({"versao_tarefa": VERSAO_TAREFA})
            _WIN.clear()
            _registrar_app("⏻ Tarefa do Windows atualizada: agora também abre o app quando você liga o PC")
            return True
    except Exception as e:
        print("tarefa antiga:", e, flush=True)
        return False


_ACORDADO = {"ligado": False}


def manter_acordado():
    """Acordou pelo horario: acende a tela e nao deixa o Windows voltar a dormir (depois de acordar pelo relogio, o
    Windows deixa a tela apagada e dorme de novo em ~2 min se nenhum programa pedir). Vale enquanto o app estiver
    aberto: o pedido fica numa linha propria que nao termina. Pode ser chamado de novo (so acende a tela outra vez)."""
    def segurar():
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x1 | 0x2)  # CONTINUOUS | SYSTEM | DISPLAY
        while True:
            time.sleep(3600)
    try:
        import ctypes
        if not _ACORDADO["ligado"]:
            _ACORDADO["ligado"] = True
            threading.Thread(target=segurar, daemon=True).start()
        # so o pedido acima NAO acende o monitor depois de acordar pelo relogio, nem o mouse 1 px (testes 06/12).
        # Tenta, em ordem: comando "ligar monitor" a todas as janelas, tecla F15 (nao faz nada em nenhum programa)
        # e o mouse 1 px. Repete 3 vezes, porque logo depois de acordar o Windows pode ainda estar voltando.
        u = ctypes.windll.user32
        for _ in range(3):
            u.PostMessageW(0xFFFF, 0x0112, 0xF170, -1)   # HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, ligar
            u.keybd_event(0x7E, 0, 0, 0)                  # F15 apertada
            u.keybd_event(0x7E, 0, 0x0002, 0)             # F15 solta
            for dx in (1, -1):
                u.mouse_event(0x0001, dx, 0, 0, 0)
            time.sleep(2)
        _registrar_app("⏻ Tela acesa e PC mantido acordado para a produção")
    except Exception as e:
        print("manter acordado:", e, flush=True)


def abrir_agora(agora=None):
    """Aberto pela tarefa (--acordado): abre num dia marcado, a partir da hora marcada. Sem limite de vezes por dia
    (06/12/2026, usuario: nenhuma regra que ele nao pediu)."""
    pc = canais.config_pc()
    lig = pc.get("ligar_pc") or {}
    agora = agora or time.localtime()
    dia = list(DIAS)[agora.tm_wday]
    if not lig.get("ativo") or dia not in (lig.get("dias") or []):
        return False
    if time.strftime("%H:%M", agora) < (lig.get("hora") or "08:00"):
        return False
    canais.gravar_json(REGISTRO, (_ler_reg() + [{"quando": time.strftime("%d/%m/%Y %H:%M", agora), "quem": "⚙ App",
                                                 "o_que": "⏻ App aberto sozinho (dia marcado)"}])[-500:])
    return True


def hibernacao_disponivel():
    """O Windows deixa hibernar neste PC? (powrprof.IsPwrHibernateAllowed: ativada e com arquivo de hibernacao)"""
    try:
        import ctypes
        return bool(ctypes.windll.powrprof.IsPwrHibernateAllowed())
    except Exception:
        return False


def _registrar_app(o_que):
    canais.gravar_json(REGISTRO, (_ler_reg() + [{"quando": time.strftime("%d/%m/%Y %H:%M"), "quem": "⚙ App",
                                                 "o_que": o_que}])[-500:])


def hibernar_agora():
    """Botao "⏻ Apaga PC" (pedido do usuario, 06/12/2026; confirmado na tela antes): hiberna o PC na hora."""
    if not hibernacao_disponivel():
        raise ValueError("Este PC não tem a hibernação ligada no Windows: não consegui apagar.")
    _registrar("⏻ Apaga PC: hibernando")
    threading.Thread(target=lambda: (time.sleep(1.5), subprocess.run(["shutdown", "/h"], creationflags=SEM_JANELA)),
                     daemon=True).start()
    return True


def _ler_reg():
    try:
        return json.load(open(REGISTRO, encoding="utf-8"))
    except Exception:
        return []


def registro(n=20):
    return list(reversed(_ler_reg()[-n:]))


# ---- 5 MINUTOS SEM ATIVIDADE DEPOIS DO AUTOMATICO: pergunta e hiberna (usuario, 13/12/2026) ----
# Vale quando o modo automatico rodou e o app ficou parado: terminou, parou por erro, foi pausado ou travou.
# So com a chave "Desligar PC automaticamente" ligada. NAO = cancela ate o automatico rodar de novo.
PARADO_S, AVISO_S = 300, 60
_VIGIA = {"n": 0}


def _cpu_ffmpeg():
    """Segundos de processador gastos pelos ffmpeg abertos pelo app (video longo pode ficar minutos sem dar noticia)."""
    import ctypes
    from ctypes import wintypes

    class ENTRADA(ctypes.Structure):
        _fields_ = [("tam", wintypes.DWORD), ("uso", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
                    ("mod", wintypes.DWORD), ("linhas", wintypes.DWORD), ("pai", wintypes.DWORD), ("pri", wintypes.LONG),
                    ("flags", wintypes.DWORD), ("nome", ctypes.c_wchar * 260)]
    k, total = ctypes.WinDLL("kernel32"), 0
    k.CreateToolhelp32Snapshot.restype = k.OpenProcess.restype = wintypes.HANDLE
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.c_void_p] * 4
    foto, e = k.CreateToolhelp32Snapshot(2, 0), ENTRADA()
    e.tam = ctypes.sizeof(e)
    vai = k.Process32FirstW(foto, ctypes.byref(e))
    while vai:
        if e.pai == os.getpid() and e.nome.lower().startswith("ff"):
            h = k.OpenProcess(0x1000, False, e.pid)
            if h:
                t = [ctypes.c_uint64() for _ in range(4)]
                if k.GetProcessTimes(h, *map(ctypes.byref, t)):
                    total += (t[2].value + t[3].value) / 1e7
                k.CloseHandle(h)
        vai = k.Process32NextW(foto, ctypes.byref(e))
    k.CloseHandle(foto)
    return total


def _perguntar(texto, segundos):
    """Janela SIM/NAO no centro da tela, na frente de tudo. True = hibernar (SIM ou sem resposta)."""
    import ctypes
    return ctypes.windll.user32.MessageBoxTimeoutW(None, texto, "YouTube Model", 0x4 | 0x30 | 0x1000 | 0x10000, 0,
                                                   int(segundos) * 1000) != 7


def _hibernar():
    subprocess.run(["shutdown", "/h"], creationflags=SEM_JANELA)


def vigiar(motivo=lambda: "O app está parado", parado=PARADO_S, aviso=AVISO_S, passo=5):
    """Chamado quando o modo automatico comeca. motivo() diz na tela por que o app esta parado."""
    import controle
    import diario
    _VIGIA["n"] += 1
    meu = _VIGIA["n"]
    controle.sinal()
    ligada = lambda: bool(canais.config_pc().get("desligar_no_fim"))

    def corre():
        quieto, visto, cpu_f, cpu_eu = 0, controle.ATIVIDADE["ts"], 0, time.process_time()
        while _VIGIA["n"] == meu:
            t0 = time.monotonic()
            time.sleep(passo)
            dt = min(time.monotonic() - t0, passo * 3)  # PC que dormiu no meio: o tempo dormindo nao conta
            try:
                f = _cpu_ffmpeg()
            except Exception:
                f = cpu_f
            eu = time.process_time()
            viva = controle.ATIVIDADE["ts"] != visto or f > cpu_f + 0.05 * dt or eu - cpu_eu > 0.6 * dt
            visto, cpu_f, cpu_eu = controle.ATIVIDADE["ts"], f, eu
            quieto = 0 if viva or not ligada() else quieto + dt
            if quieto < parado:
                continue
            if not hibernacao_disponivel():
                diario.anotar("Desligar PC automaticamente: este PC não tem a hibernação ligada no Windows; ficou ligado.")
                return
            diario.anotar(f"{motivo()}. 5 minutos sem atividade: perguntando se o PC pode hibernar (sem resposta em 1 minuto = sim).")
            sim = _perguntar(f"{motivo()} e não há atividade há 5 minutos.\n\nO PC entrará em hibernação. Deseja permitir?\n\n"
                             "SIM = hibernar agora     NÃO = cancelar e deixar o PC ligado\n(sem resposta em 1 minuto, o PC hiberna)", aviso)
            if not sim:
                diario.anotar("Hibernação cancelada por você. Só volta a perguntar depois que o automático rodar de novo.")
                return
            if _VIGIA["n"] != meu or controle.ATIVIDADE["ts"] != visto or not ligada():
                diario.anotar("O app voltou a trabalhar enquanto perguntava: não hibernei.")
                quieto = 0
                continue
            diario.anotar("Hibernando o PC.")
            _registrar_app("🔌 Hibernando o PC (5 min sem atividade)")
            _hibernar()
            return  # ao religar, so vigia de novo quando o automatico rodar
    threading.Thread(target=corre, daemon=True).start()
