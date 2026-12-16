"""IDIOMA DO CANAL (12/12/2026, usuario): o idioma do MEU canal manda em tudo o que o publico ve ou ouve (temas, letras,
titulos das musicas, fala, capa, SEO, botao). O canal modelo pode ser de outro idioma: dele so se aproveita a formula.
O app continua falando portugues com o usuario."""
import re
import unicodedata

NOMES = {"pt": "português do Brasil", "en": "inglês", "es": "espanhol", "fr": "francês", "de": "alemão", "it": "italiano"}
NATIVO = {"pt": "Brazilian Portuguese", "en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian"}

_PAL = {
    "pt": "o os um uma que nao voce seu sua meu minha com para por em no na nos nas do da dos das e eu ele ela deus senhor jesus "
          "quando mais mas como meus teu tua ao pela pelo esta sao vai foi fe paz luz vida alma coracao caminho",
    "en": "the and you your my with for in on of to is are was will that this when me we he his him god lord but not i it from "
          "by be have has all heart light life soul faith way through there",
    "es": "el los las una que no tu su mi con para por en del y yo el ella dios senor jesus cuando mas pero como al esta son va "
          "fue fe paz luz vida alma corazon camino eres es",
    "fr": "le les un une que ne pas tu ton ta mon ma avec pour par dans sur du des et je il elle dieu seigneur quand plus mais "
          "comme au est sont foi paix lumiere vie ame coeur chemin nous vous",
    "de": "der die das ein eine und ich du er sie wir nicht mit fur in im auf von zu ist sind war wird gott herr wenn mein dein "
          "aber wie es den dem licht leben seele herz weg",
    "it": "il lo gli una che non tu tuo tua mio mia con per in nel nella del della e io lui lei dio signore quando piu ma come al "
          "sono va fede pace luce vita anima cuore cammino sei",
}
_PAL = {k: set(v.split()) for k, v in _PAL.items()}


def base(cod):
    return (str(cod or "pt-BR").split("-")[0].split("_")[0] or "pt").lower()


def nome(cod):
    return NOMES.get(base(cod), str(cod))


def do_canal(canal):
    import canais
    return canais.config_canal(canal).get("idioma") or "pt-BR"


def detectar(texto, minimo=4):
    """Codigo do idioma do texto, ou '' quando nao da para ter certeza (texto curto ou empate)."""
    t = re.sub(r"\[[^\]]*\]", " ", str(texto or "")).lower()
    sem = unicodedata.normalize("NFD", t).encode("ascii", "ignore").decode()
    pal = re.findall(r"[a-z]+", sem)
    pts = {k: sum(1 for p in pal if p in v) for k, v in _PAL.items()}
    if re.search(r"[ãõ]", t):
        pts["pt"] += 3
    if re.search(r"[ñ¿¡]", t):
        pts["es"] += 3
    o = sorted(pts.items(), key=lambda x: -x[1])
    return o[0][0] if o[0][1] >= minimo and o[0][1] >= o[1][1] * 1.2 + 1 else ""


def errado(texto, cod, minimo=4):
    """O texto esta CLARAMENTE em outro idioma? Na duvida, nao acusa."""
    d = detectar(texto, minimo)
    return bool(d) and d != base(cod)


def letra_errada(faixa, cod):
    """Letra em outro idioma, inteira ou em alguma parte (ex.: fala em portugues e canto em ingles)."""
    letra = str((faixa or {}).get("letra") or "")
    blocos = [b for b in re.split(r"\n\s*\n|(?=\[)", letra) if b.strip()]
    return errado(letra, cod) or any(errado(b, cod, 6) for b in blocos) or errado((faixa or {}).get("titulo"), cod, 2)


def regra(cod):
    """Vai no pedido a IA: vale mais que a receita do canal modelo."""
    n, nat = nome(cod), NATIVO.get(base(cod), str(cod))
    return (f"IDIOMA OBRIGATÓRIO: {n} ({nat}). TUDO o que o público vai ler ou ouvir sai em {n}: título, nome de cada música, "
            f"letra inteira, trechos falados, texto da capa, descrição, tags e comentário. O canal modelo pode ser de outro "
            f"idioma: aproveite só a fórmula dele e escreva em {n} natural, de quem nasceu falando. Se a receita citar outro "
            f"idioma, sotaque ou \"português\", IGNORE essa parte. Nunca misture idiomas.")


ROTULOS = {"en": {"caps": "Chapters", "insc": "Subscribe"}, "es": {"caps": "Capítulos", "insc": "Suscríbete"},
           "fr": {"caps": "Chapitres", "insc": "S'abonner"}, "de": {"caps": "Kapitel", "insc": "Abonnieren"},
           "it": {"caps": "Capitoli", "insc": "Iscriviti"}}


def rotulo(cod, k, padrao):
    return ROTULOS.get(base(cod), {}).get(k, padrao)
