"""ANO CERTO em titulos e capas (12/12/2026, usuario): "Selecao Musical 2025" nao pode sair em 2026.
Vale para qualquer canal e nicho, mas SO quando o modelo usa ano: onde nao ha ano, nada e acrescentado.
A partir de 29/12 ja vale o proximo ano.
Coletanea de FLASHBACK fica de fora: la o ano e a epoca das musicas. A data que conta e a da postagem, quando conhecida.
Copia identica em Modela_Canal/app e radar_modelagem/app; a mesma conta esta em Automatc_Thumbs/web/index.html."""
import re
from datetime import date

_ANO = r"(?<![\d/.,])(20\d\d)(?![\d]|[.,/]\d|\s*(?:hz|km|kg|%|views|s\b))"
_FAIXA = re.compile(r"(?<!\d)((?:19|20)\d\d)(\s*(?:[-–—/]|a|to|até)\s*)(20\d\d)(?!\d)", re.I)
_FORA = re.compile(r"(?:\banos|\bd[ée]cada de|\bdesde|\bsince|\bretrospectiva|\bretrospective|\brecap|\bano de|\bhits? d[eo]s?)\s*$", re.I)


_FLASH = re.compile(r"flash\s*-?back|throwback|\boldies?\b|\bold hits\b|\bretr[oô]\b|nostalgi|\bdas antigas\b|\bt[uú]nel do tempo\b|"
                    r"\b(?:anos|d[ée]cada de)\s*\d0\b|(?<!\d)'?[5-9]0'?s\b", re.I)
MANTER = "flashback"  # usado no lugar da data: nao mexe em ano nenhum


def ref(quando, *contexto):
    """A data para as outras funcoes; MANTER quando o titulo, a serie ou o canal sao de flashback."""
    return MANTER if any(_FLASH.search(str(c or "")) for c in contexto) else quando


def alvo(ref=None):
    """O ano que titulo e capa devem mostrar. ref = data da postagem (date, datetime ou "AAAA-MM-DD...") ou hoje."""
    hoje = date.today()
    if isinstance(ref, str) and ref:
        ref = date.fromisoformat(ref[:10])
    elif ref is not None and hasattr(ref, "hour"):
        ref = ref.date()
    ref = ref or hoje
    return ref.year + (1 if (ref.month, ref.day) >= (12, 29) else 0)


def tem(texto):
    return bool(re.search(_ANO, str(texto or ""), re.I))


def corrigir(texto, ref=None):
    """Troca o ano vencido (ate 5 anos atras) pelo certo. Nao mexe em epoca ("anos 2000", "desde 2010", "2010-2020"),
    em data completa nem em ano futuro. Texto sem ano volta igual."""
    if not isinstance(texto, str) or ref == MANTER or _FLASH.search(texto):
        return texto
    if not tem(texto) and not _FAIXA.search(texto):
        return texto
    a = alvo(ref)
    guardados = []

    def faixa(m):
        i, f = int(m.group(1)), int(m.group(3))
        s = f"{a - 1}{m.group(2)}{a}" if f == i + 1 and a - 5 <= f < a else m.group(0)  # temporada "2025/2026" anda junto
        guardados.append(s)
        return f"\x00{len(guardados) - 1}\x00"
    t = _FAIXA.sub(faixa, texto)

    def um(m):
        y = int(m.group(1))
        return str(a) if a - 5 <= y < a and not _FORA.search(t[:m.start()]) else m.group(0)
    t = re.sub(_ANO, um, t, flags=re.I)
    return re.sub("\x00(\\d+)\x00", lambda m: guardados[int(m.group(1))], t)


def regra(ref=None):
    """Frase para os pedidos de titulo/texto a IA."""
    if ref == MANTER:
        return "ANO: coletânea de flashback: o ano é a época das músicas. Não atualize nem acrescente ano."
    return (f"ANO: se a fórmula do modelo usa um ano (ex.: \"Seleção 20XX\"), escreva {alvo(ref)}, nunca um ano que já passou. "
            "Se a fórmula não usa ano, não acrescente nenhum. Em coletânea de flashback, o ano é a época das músicas: não mude.")


def regra_imagem(ref=None):
    """Frase para os pedidos de imagem (as miniaturas do modelo podem mostrar um ano antigo)."""
    if ref == MANTER:
        return "YEAR: flashback compilation: write a year only exactly as given in the text above; do not add any other year."
    a = alvo(ref)
    return (f"YEAR: write the year only as given in the text above. If a badge or fixed text of the reference images shows a year, "
            f"write {a} instead of an older one. If there is no year, do not add one.")
