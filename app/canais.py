"""CANAIS do Modela Canal: acha a pasta de trabalho de cada canal e guarda as configuracoes POR CANAL.

- Pasta comum a todos os apps: Documentos\\Canais\\<Canal>\\ (pastas.py). O canal e achado pela ficha
  00_Ficha_do_Canal\\canal.json ("canal" = id do YouTube). So canal com modelagem concluida abre as abas.
- Regra V94: o Modela Canal cria so as subpastas que usa e que faltam (pastas.DO_MODELA); nada de outro app e
  apagado, renomeado ou sobrescrito. Na ficha so acrescenta o nome do app na lista "apps".
- Cada canal guarda as suas configuracoes (usuario, 03/12/2026): 00_Ficha_do_Canal\\config_app.json.
  So o que e do PC (aparencia, iniciar com o Windows, ligar/desligar o PC, conexao com o Claude) fica em
  %LOCALAPPDATA%\\ModelaCanal\\pc.json e vale para todos os canais.
"""
import ctypes
import json
import os
import re
import threading
import time

import cofre
import pastas

_trava = threading.Lock()


def _documentos():
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
        return buf.value
    return os.path.join(os.path.expanduser("~"), "Documents")


# os testes trocam esta pasta por uma temporaria (variavel MODELA_CANAIS)
BASE = os.environ.get("MODELA_CANAIS") or os.path.join(_documentos(), "Canais")
PC = os.path.join(cofre.BASE, "pc.json")


def ler_json(arq, padrao=None):
    try:
        with open(arq, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {} if padrao is None else padrao


def gravar_json(arq, d):
    os.makedirs(os.path.dirname(arq), exist_ok=True)
    tmp = arq + ".tmp"
    with _trava:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())  # queda de luz: o arquivo vai para o disco antes de trocar
        # OneDrive/antivírus seguram o arquivo por instantes (WinError 5/32): tenta de novo por até ~10 s
        for n in range(40):
            try:
                os.replace(tmp, arq)
                return
            except PermissionError:
                if n == 39:
                    raise
                time.sleep(0.25)


# ---------------- pasta do canal ----------------
def todos():
    """Canais com pasta de trabalho neste computador."""
    if not os.path.isdir(BASE):
        return []
    ps = [os.path.join(BASE, n) for n in sorted(os.listdir(BASE))]
    return [c for c in (ler_json(pastas.ficha(p)).get("canal") for p in ps if os.path.isdir(p) and pastas.nova(p)) if c]


def pasta_do_canal(canal):
    """Pasta oficial do canal (com a ficha) ou None."""
    if not canal or not os.path.isdir(BASE):
        return None
    for n in sorted(os.listdir(BASE)):
        p = os.path.join(BASE, n)
        if os.path.isdir(p) and pastas.nova(p) and ler_json(pastas.ficha(p)).get("canal") == canal:
            return p
    return None


def renomear_pasta_do_canal(canal, nome_novo):
    """A pasta segue o NOME do canal (12/12/2026, usuario): renomeia no lugar (sem copiar), acerta o nome na ficha e troca o
    caminho antigo nos arquivos que o guardam (temas.json, identidade.json, ficha). Nada e apagado. Devolve a pasta nova."""
    import re
    import unicodedata
    p = pasta_do_canal(canal)
    if not p:
        raise ValueError("Pasta do canal nao encontrada.")
    base_ = re.sub(r"[^A-Za-z0-9]+", "_", unicodedata.normalize("NFD", nome_novo or "").encode("ascii", "ignore").decode()).strip("_")[:60]
    if not base_:
        raise ValueError("Nome invalido.")
    novo = os.path.join(BASE, base_)
    if os.path.normcase(novo) != os.path.normcase(p):
        if os.path.exists(novo):
            raise ValueError(f"Ja existe uma pasta {base_}; nao mexi em nada.")
        os.rename(p, novo)
        for raiz, _, arqs in os.walk(novo):
            for a in arqs:
                if a.lower() in ("temas.json", "identidade.json", "canal.json", "agenda.json", "fila_automatica.json"):
                    f = os.path.join(raiz, a)
                    try:
                        t = open(f, encoding="utf-8").read()
                        if p in t or p.replace("\\", "\\\\") in t:
                            open(f, "w", encoding="utf-8").write(t.replace(p.replace("\\", "\\\\"), novo.replace("\\", "\\\\")).replace(p, novo))
                    except OSError:
                        pass
    f = ler_json(pastas.ficha(novo))
    f["nome"] = nome_novo
    gravar_json(pastas.ficha(novo), f)
    return novo


def ficha(canal):
    p = pasta_do_canal(canal)
    return ler_json(pastas.ficha(p)) if p else {}


def preparar(canal):
    """Cria SO as subpastas do Modela Canal que faltam e marca o app na ficha (sem trocar nada que ja existe)."""
    p = pasta_do_canal(canal)
    if not p:
        return None
    pastas.criar(p, pastas.DO_MODELA)
    arq = pastas.ficha(p)
    c = ler_json(arq)
    apps = c.get("apps") or []
    if "Modela Canal" not in apps:
        c["apps"] = apps + ["Modela Canal"]
        gravar_json(arq, c)
    return p


def criar_pasta(canal, nome, handle=None, foto=None):
    """Canal proprio, sem modelagem no Radar (ex.: Louvor com Inteligencia, 03/12/2026): o Modela Canal cria a pasta
    com a ficha. Se ja existir pasta deste canal (de outro app), so aproveita. Nome ocupado -> _2, _3..."""
    import re
    import time
    import unicodedata
    p = pasta_do_canal(canal)
    if p:
        return preparar(canal)
    base = re.sub(r"[^A-Za-z0-9]+", "_", unicodedata.normalize("NFD", nome or "").encode("ascii", "ignore").decode()).strip("_")[:60] or "Meu_Canal"
    p, n = os.path.join(BASE, base), 2
    while os.path.exists(p):
        p, n = os.path.join(BASE, f"{base}_{n}"), n + 1
    pastas.criar(p, pastas.DO_MODELA)
    hd = (handle or "").lstrip("@")
    gravar_json(pastas.ficha(p), {"canal": canal, "nome": nome, "handle": "@" + hd if hd else "",
                                  "link": f"https://www.youtube.com/@{hd}" if hd else f"https://www.youtube.com/channel/{canal}",
                                  "foto": foto, "modelo": {}, "sem_modelagem": True,
                                  "criada_em": time.strftime("%d/%m/%Y %H:%M"), "feito_por": "Modela Canal", "apps": ["Modela Canal"]})
    return p


# ---------------- configuracoes ----------------
CANAL_PADRAO = {
    "idioma": "pt-BR",             # idioma dos temas/titulos deste canal (os campeoes do modelo sao adaptados para ele)
    "navegador": "chrome",          # Chrome ou Edge (a Suno e sempre pelo Chrome)
    "video": {"qualidade": "1080p", "legenda": "arquivo",  # 06/12/2026: 720p|1080p; legenda .srt (rapido) ou na imagem
              # musicas do video (musicas.py): so as do tema, ou completar com a biblioteca; alvo 0 = da modelagem
              "musicas": {"modo": "tema", "alvo_min": 0, "variar_pct": 15, "dif_min": 1}},
    "cenas": {"fonte": "auto"},     # 06/12/2026: auto (pela receita) | pexels_video | pexels_foto | flow | eu (cenas_robo.py)
    "vigia_horas": 6,               # vigia do canal modelo
    "publico": "clique",            # analise do publico so quando clicar
    "chave_ia": "propria",          # cada canal pode usar a sua chave
    "musica": {"modo": "manual", "criadora": "Suno", "master": "leve", "nao_repetir": 5},
    "editor": {},                   # Editor do video (Fase 4): legenda, Inscreva-se, efeitos, predefinicoes
    "automacao": {"qt": 2, "retomar": True, "reorg": True, "margem_h": 3, "min_dias": 2},
}
PC_PADRAO = {"aparencia": "escuro", "iniciar_windows": False, "ligar_pc": {"ativo": False, "hora": "08:00",
             "dias": ["seg", "ter", "qua", "qui", "sex"]}, "desligar_no_fim": False, "canal_ativo": None}


def _mesclar(padrao, d):
    out = json.loads(json.dumps(padrao))
    for k, v in (d or {}).items():
        out[k] = _mesclar(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def gerador_audio(canal):
    """Quem cria e baixa as musicas deste canal (14/12/2026, usuario): "suno" (padrao, como sempre foi) ou "nuivi"."""
    try:
        c = (config_canal(canal).get("musica") or {}).get("criadora")
    except Exception:
        c = None
    return "nuivi" if str(c or "").strip().lower() == "nuivi" else "suno"


NOME_GERADOR = {"suno": "Suno", "nuivi": "NUIVI"}


def config_canal(canal):
    p = pasta_do_canal(canal)
    d = ler_json(os.path.join(p, pastas.NOVO["ficha"], "config_app.json")) if p else {}
    if p and not (d or {}).get("idioma"):  # nunca escolhido no Modela: vale o idioma configurado no Radar (12/12/2026)
        i = idioma_do_radar(p)
        if i:
            d = {**(d or {}), "idioma": i}
    return _mesclar(CANAL_PADRAO, d)


def modelagem_mais_nova(pasta_canal):
    """Pasta da ultima modelagem do Radar (a data esta no fim do nome: ..._AAAA-MM-DD_HHMM), ou ''."""
    b = pastas.sub(pasta_canal, "identidade")
    if not os.path.isdir(b):
        return ""
    subs = [os.path.join(b, x) for x in os.listdir(b) if os.path.isfile(os.path.join(b, x, "identidade.json"))]

    def data(x):
        m = re.search(r"(\d{4}-\d{2}-\d{2}_\d{4})$", x)
        return (m.group(1) if m else "", os.path.getmtime(os.path.join(x, "identidade.json")))
    return max(subs, key=data) if subs else ""


_IDIOMA_RADAR = {}


def idioma_do_radar(pasta_canal):
    m = modelagem_mais_nova(pasta_canal)
    if not m:
        return ""
    a = os.path.join(m, "identidade.json")
    k = (a, os.path.getmtime(a))
    if k not in _IDIOMA_RADAR:
        i = str((ler_json(a) or {}).get("idioma") or "")
        _IDIOMA_RADAR[k] = "pt-BR" if i.lower().startswith("pt") else i.split("-")[0].lower()
    return _IDIOMA_RADAR[k]


def gravar_config_canal(canal, mudancas):
    p = pasta_do_canal(canal)
    if not p:
        raise ValueError("Este canal ainda não tem a pasta de trabalho (modelagem não concluída).")
    arq = os.path.join(p, pastas.NOVO["ficha"], "config_app.json")
    d = _mesclar(ler_json(arq), mudancas)
    gravar_json(arq, d)
    return _mesclar(CANAL_PADRAO, d)


def config_pc():
    return _mesclar(PC_PADRAO, _visual_novo(ler_json(PC)))


def _visual_novo(d):
    """12/12/2026 (visual novo, escolha do usuario): o claro roxo e o padrao; quem quiser volta ao escuro em Configuracoes."""
    d = dict(d or {})
    return d if d.get("visual") == 2 else {**d, "visual": 2, "aparencia": "claro"}


_trava_pc = threading.Lock()  # ler + juntar + gravar o pc.json de uma vez so (dois pedidos juntos nao se apagam)


def gravar_config_pc(mudancas):
    with _trava_pc:
        d = _mesclar(_visual_novo(ler_json(PC)), mudancas)
        gravar_json(PC, d)
    return _mesclar(PC_PADRAO, d)
