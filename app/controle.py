"""Pausar, Continuar e Cancelar (10/12/2026).

Cada trabalho longo roda numa linha propria com um Controle. O codigo passa por ponto() a cada aviso de andamento;
o ffmpeg e SUSPENSO (nao encerrado) enquanto estiver pausado. Cancelado e BaseException de proposito: os
"except Exception" do app nao podem engolir um cancelamento.
"""
import ctypes
import os
import threading
import time


ATIVIDADE = {"ts": time.time(), "msg": None, "mudou": time.time()}  # ultimo sinal de vida do app (ver energia.vigiar)


def sinal(msg=None):
    """O app andou (ou a pessoa mexeu nele). A mesma mensagem repetida por mais de 30 min deixa de contar: travou."""
    agora = time.time()
    if msg is None or msg != ATIVIDADE["msg"]:
        ATIVIDADE["msg"], ATIVIDADE["mudou"] = msg, agora
    if agora - ATIVIDADE["mudou"] < 1800:
        ATIVIDADE["ts"] = agora


class Cancelado(BaseException):
    pass


class Controle:
    def __init__(self):
        self.pausado = False
        self.cancelar = ""      # "" | "tema" | "tudo"

    def ponto(self):
        while self.pausado and not self.cancelar:
            time.sleep(0.5)
        if self.cancelar:
            raise Cancelado()


_local = threading.local()


def usar(c):
    _local.c = c


def atual():
    return getattr(_local, "c", None)


def avisador(c, avisar):
    """avisar(pct, msg) que tambem para aqui quando a pessoa pausa ou cancela."""
    def f(p, m):
        c.ponto()
        sinal((p, m))
        avisar(p, m)
    return f


def suspender(proc, sim):
    if os.name == "nt":
        (ctypes.windll.ntdll.NtSuspendProcess if sim else ctypes.windll.ntdll.NtResumeProcess)(ctypes.c_void_p(int(proc._handle)))


_job = None


def prender(proc):
    """Se o app for fechado (mesmo com o ffmpeg suspenso), o Windows encerra o ffmpeg junto: nao sobra processo parado."""
    global _job
    if os.name != "nt":
        return
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    if _job is None:
        class BASICO(ctypes.Structure):
            _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                        ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD), ("f", ctypes.c_size_t),
                        ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

        class TOTAL(ctypes.Structure):
            _fields_ = [("basico", BASICO), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        _job = k.CreateJobObjectW(None, None)
        info = TOTAL()
        info.basico.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(_job, 9, ctypes.byref(info), ctypes.sizeof(info))
    k.AssignProcessToJobObject(_job, int(proc._handle))
