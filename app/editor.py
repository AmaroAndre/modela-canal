"""🎨 EDITOR DO VIDEO (plano 4.19, usuario 03/12/2026). Tudo o que vai por cima das cenas, por canal e por formato
(longo 16:9 e Short 9:16): legenda, Inscreva-se animado, espectro de audio, marca d'agua e efeitos visuais, com
predefinicoes salvas e previa aprovada. Fica em <pasta do canal>\\00_Ficha_do_Canal\\editor.json (unico de cada canal:
um canal nunca usa o editor de outro). A tela (index.html) desenha a previa; aqui so guarda e entrega para a montagem.
Posicoes e tamanhos em % da tela (x/y = centro do item; tam = % da largura), iguais em qualquer resolucao.
"""
import copy
import os
import time

import canais
import pastas

# padrao de fabrica = os "padroes aprovados para a producao" do plano 4.19 (o mesmo do prototipo)
BASE = {
    "longo": {"leg": {"on": False, "x": 50, "y": 74, "tam": 2.4, "estilo": "simples", "caixa": False, "maius": False, "minus": False, "op": 100},
              "insc": {"on": False, "x": 80, "y": 22, "tam": 24, "texto": "Inscreva-se", "inicio": 10, "cada": 5},
              "esp": {"on": False, "x": 50, "y": 57, "tam": 50, "modelo": "barras", "cor": "#ffffff", "op": 80, "alt": 8},
              "video": {"capa": True},
              "wm": {"on": True, "x": 7, "y": 20, "tam": 7},
              "fx": {"lista": [], "int": 50, "vel": 5}},
    "short": {"leg": {"on": False, "x": 50, "y": 60, "tam": 5.2, "estilo": "simples", "caixa": False, "maius": False, "minus": False, "op": 100},
              "insc": {"on": False, "x": 43, "y": 50, "tam": 43, "texto": "Inscreva-se", "inicio": 3, "cada": 0},
              "esp": {"on": False, "x": 43, "y": 42, "tam": 66, "modelo": "barras", "cor": "#ffffff", "op": 80, "alt": 8},
              "video": {"capa": True, "tempo": 60},
              "wm": {"on": False, "x": 14, "y": 14, "tam": 14},
              "fx": {"lista": [], "int": 50, "vel": 5}},
}
FMT = ("longo", "short")


def _arq(canal):
    p = canais.pasta_do_canal(canal)
    if not p:
        raise ValueError("Este canal não tem a pasta de trabalho.")
    return os.path.join(pastas.sub(p, "ficha"), "editor.json")


def _completo(cfg, fmt):
    """Junta o salvo com o padrao (item novo de uma versao futura ganha o valor padrao, nada se perde)."""
    out = copy.deepcopy(BASE[fmt])
    for k, v in (cfg or {}).items():
        if k in out and isinstance(v, dict):
            out[k].update(v)
    if (cfg or {}).get("predef"):  # nome da predefinicao selecionada
        out["predef"] = cfg["predef"]
    if out["leg"].get("estilo") == "grande":  # estilo retirado a pedido do usuario (09/12/2026)
        out["leg"]["estilo"] = "simples"
    return out


def _no_idioma(canal, cfg):
    """Botao no texto padrao em portugues e canal de outro idioma: sai no idioma do canal. Texto mudado pela pessoa fica."""
    import idioma
    if cfg["insc"].get("texto") == "Inscreva-se":
        cfg["insc"]["texto"] = idioma.rotulo(idioma.do_canal(canal), "insc", "Inscreva-se")
    return cfg


def ler(canal):
    d = canais.ler_json(_arq(canal)) or {}
    import camadas
    return {"logo": bool(camadas.achar_logo(canais.pasta_do_canal(canal))),
            "cfg": {f: _no_idioma(canal, _completo((d.get("cfg") or {}).get(f), f)) for f in FMT},
            "presets": {f: list((d.get("presets") or {}).get(f) or []) for f in FMT},
            "aprovado": {f: bool((d.get("aprovado") or {}).get(f)) for f in FMT},
            "aprovado_em": d.get("aprovado_em") or {}, "zonas": d.get("zonas", True),
            "base": BASE, "salvo_em": d.get("salvo_em")}


def do_tema(canal, tid, fmt="longo"):
    """O ajuste do canal com os efeitos proprios do tema, se ele tiver (ex.: neve so no video de fim de ano, 14/12/2026)."""
    import producao
    cfg = ler(canal)["cfg"][fmt]
    t = producao._tema(canal, tid)[1]
    if t.get("efeitos"):
        cfg["fx"] = {**cfg["fx"], **t["efeitos"]}
    if t.get("legenda"):  # "imagem" (gravada na tela) ou "arquivo": so neste video
        cfg["leg"] = {**cfg["leg"], "on": True, **(t.get("legenda_ajuste") or {})}
    return cfg


def gravar(canal, novo):
    """A tela manda o estado inteiro do editor. Aprovar grava a hora; mudar qualquer coisa desaprova (a tela faz)."""
    ant = canais.ler_json(_arq(canal)) or {}
    apr_em = dict(ant.get("aprovado_em") or {})
    aprovado = {f: bool((novo.get("aprovado") or {}).get(f)) for f in FMT}
    for f in FMT:
        if aprovado[f] and not (ant.get("aprovado") or {}).get(f):
            apr_em[f] = time.strftime("%d/%m/%Y %H:%M")
        if not aprovado[f]:
            apr_em.pop(f, None)
    d = {"cfg": {f: _completo((novo.get("cfg") or {}).get(f), f) for f in FMT},
         "presets": {f: [{"nome": str(p.get("nome") or "")[:60], "cfg": _completo(p.get("cfg"), f)}
                         for p in ((novo.get("presets") or {}).get(f) or [])][:30] for f in FMT},
         "aprovado": aprovado, "aprovado_em": apr_em, "zonas": bool(novo.get("zonas", True)),
         "salvo_em": time.strftime("%d/%m/%Y %H:%M")}
    canais.gravar_json(_arq(canal), d)
    return ler(canal)


NOMES_FX = {"particulas": "partículas de luz", "nevoa": "névoa suave", "grao": "grão de filme", "vinheta": "vinheta",
            "neve": "neve", "neve_leve": "neve leve", "raio": "raio de luz", "bokeh": "luzes desfocadas", "estrelas": "estrelas piscando",
            "vaza": "vazamento de luz", "quente": "cor quente", "fria": "cor fria", "desfoque": "bordas desfocadas",
            "chuva": "chuva", "petalas": "pétalas caindo", "folhas": "folhas caindo", "pb": "preto e branco",
            "aureola": "auréola dourada"}


def texto(cfg, fmt):
    """O ajuste em portugues simples, para o LEIA_MONTAGEM (vale para o motor do app e para qualquer Claude)."""
    lg = fmt == "longo"
    L, I, E, M, F = cfg["leg"], cfg["insc"], cfg["esp"], cfg["wm"], cfg["fx"]
    pos = lambda x: f"centro em {x['x']}% da largura e {x['y']}% da altura"
    linhas = [f"## Editor do vídeo — {'vídeo longo 16:9' if lg else 'Short 9:16'}"]
    linhas.append(f"- Começar com a capa: {'SIM' if cfg.get('video', {}).get('capa', True) else 'NÃO (começa direto nas cenas)'}")
    linhas.append(f"- Legenda: {'LIGADA' if L['on'] else 'desligada'}" + (
        f" — estilo {L['estilo']}, letra {L['tam']}% da largura, {pos(L)}, opacidade {L.get('op', 100)}%"
        f"{', fundo escuro atrás' if L.get('caixa') else ''}{', TUDO EM CAIXA ALTA' if L.get('maius') else ', tudo em caixa baixa' if L.get('minus') else ''}; no máximo 2 linhas, com sombra." if L["on"] else ""))
    linhas.append(f"- Inscreva-se animado: {'LIGADO' if I['on'] else 'desligado'}" + (
        f" — texto {I['texto'].upper()}, largura {I['tam']}% da tela, {pos(I)}, 1ª vez aos {I['inicio']} s"
        + (f", repete a cada {I['cada']} min" if lg and I.get("cada") else ", só 1 vez")
        + ". Animação: mãozinha clica em 👍 → INSCREVA-SE (vira ✓ INSCRITO) → 🔔 e tudo some." if I["on"] else ""))
    linhas.append(f"- Espectro de áudio: {'LIGADO' if E['on'] else 'desligado'}" + (
        f" — modelo {E['modelo']}, cor {E['cor']}, largura {E['tam']}%, altura das barras {E.get('alt', 8)}% da tela, {pos(E)}, opacidade {E['op']}%"
        " (mexe com a música de verdade: ffmpeg showfreqs/showwaves)." if E["on"] else ""))
    linhas.append(f"- Marca d'água (logo do canal, 01_Identidade_Visual): {'LIGADA' if M['on'] else 'desligada'}" + (
        f" — largura {M['tam']}%, {pos(M)}, opacidade 70%." if M["on"] else ""))
    fx = [NOMES_FX.get(k, k) for k in F.get("lista") or []]
    linhas.append("- Efeitos visuais: " + (", ".join(fx) + f" — intensidade {F['int']}%"
                  + (f", velocidade da auréola {F['vel']}" if "aureola" in (F.get("lista") or []) else "")
                  + "; por cima das cenas e por baixo da legenda e do Inscreva-se." if fx else "nenhum."))
    return linhas


def para_montagem(canal):
    """O que vai para o montagem.json do tema: o ajuste APROVADO de cada formato (ou o atual, marcado nao aprovado)."""
    d = ler(canal)
    return {f: {"aprovado": d["aprovado"][f], "aprovado_em": d["aprovado_em"].get(f), "ajuste": d["cfg"][f]} for f in FMT}
