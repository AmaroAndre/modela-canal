"""ABA INICIO: o resumo do canal ativo, tirado da mesma conta da Agenda (agenda.visao) e dos Temas.

- Proximo video longo e proximo Short (inclusive os ja programados no YouTube), com data e hora.
- Temas na fila, atrasados em vermelho, avisos (mes sem temas, ritmo nao definido...).
"""
from datetime import datetime

import agenda
import canais
import temas


def resumo(canal, agora=None):
    agora = agora or datetime.now().replace(second=0, microsecond=0)
    if not canais.pasta_do_canal(canal):
        return {"pronto": False}
    import producao
    producao.marcar_no_ar(canal, agora.isoformat(timespec="minutes"))
    v = agenda.visao(canal, agora)
    lista = temas.ler(canal)["temas"]
    agora_s = agora.isoformat(timespec="minutes")
    futuros = [x for x in v["itens"] if x["quando"] >= agora_s]
    prox = lambda f: next((x for x in futuros if x["formato"] == f), None)
    fila = [t for t in lista if t.get("situacao") in ("sugerido", "produzindo")]
    avisos = list(v["avisos"])
    if not lista:
        avisos.insert(0, "Ainda não há temas. Adicione na aba 💡 Temas e a Agenda se monta sozinha.")
    return {"pronto": True, "proximo_longo": prox("longo"), "proximo_short": prox("short"),
            "na_fila": len(fila), "produzindo": sum(1 for t in fila if t.get("situacao") == "produzindo"),
            "publicados": sum(1 for t in lista if t.get("situacao") == "publicado"),
            "atrasados": [x for x in v["itens"] if x.get("atrasado")][:10], "proximos": futuros[:6],
            "avisos": avisos, "ritmo": v["ritmo"]}
