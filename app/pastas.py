"""ORGANIZACAO DA PASTA DE TRABALHO DE CADA CANAL (comum a todos os apps: Radar, Modela Canal, Thumbs, Editor).

Decisao do usuario (03/12/2026): Documentos\\Canais\\<Nome_do_Canal>\\ com subpastas numeradas, nada solto:

    00_Ficha_do_Canal\\     canal.json (meu canal + canal modelo) e LEIA_PASTA.txt
    01_Identidade_Visual\\  logo, banner, marca d'agua, identidade.json de cada modelagem, copias "antes"
    02_Canal_Modelo\\       dados do canal modelo: ritmo, raio-X, receita visual, configuracao de montagem
    03_Temas\\              temas.json + uma pasta por tema:
        T01_<tema>\\  01_Audio  02_Capa  03_Cenas  04_SEO  05_Montagem  06_Video_Final
    04_Agenda\\             agenda.json
    05_Audios\\             as musicas do canal + catalogo.json
    06_Capas_Thumbs\\       referencias e capas do Automatc Thumbs
    07_Desempenho\\         numeros do meu canal e do modelo (Modela Canal)

Pastas de canal ANTIGAS (antes do Concluir modelagem) seguem com os nomes velhos (identidade_visual, dados_do_canal,
temas, <Nicho>-Audios) ate serem convertidas pelo ✅ Concluir modelagem. Um so lugar para os nomes: este arquivo.
"""
import os

NOVO = {"ficha": "00_Ficha_do_Canal", "identidade": "01_Identidade_Visual", "modelo": "02_Canal_Modelo",
        "temas": "03_Temas", "agenda": "04_Agenda", "audios": "05_Audios", "thumbs": "06_Capas_Thumbs",
        "desempenho": "07_Desempenho"}
ANTIGO = {"identidade": "identidade_visual", "modelo": "dados_do_canal", "temas": "temas"}
TEMA = {"audio": "01_Audio", "capa": "02_Capa", "cenas": "03_Cenas", "seo": "04_SEO", "montagem": "05_Montagem",
        "video_final": "06_Video_Final"}

LEIA = """PASTA DE TRABALHO DO CANAL (a mesma para todos os apps)

00_Ficha_do_Canal     dados do canal e do canal modelo (canal.json)
01_Identidade_Visual  logo, banner, marca d'agua e as modelagens
02_Canal_Modelo       o que foi aprendido do canal modelo (ritmo, raio-X, receita visual)
03_Temas              lista de temas (temas.json) e uma pasta por tema:
                      01_Audio  02_Capa  03_Cenas  04_SEO  05_Montagem  06_Video_Final
04_Agenda             datas e horarios de postagem
05_Audios             as musicas do canal
06_Capas_Thumbs       capas e referencias do Automatc Thumbs
07_Desempenho         numeros do canal

Cada aplicativo cria so as pastas que usa; as outras aparecem quando o app que precisa delas for usado.
Nao renomeie estas pastas: os apps usam esses nomes.
"""


def nova(pasta):
    """A pasta ja esta no formato novo (tem a ficha)?"""
    return bool(pasta) and os.path.isdir(os.path.join(pasta, NOVO["ficha"]))


def sub(pasta, k):
    """Caminho da subpasta k ('identidade', 'modelo', 'temas', ...) do canal, no formato da pasta."""
    if nova(pasta) or k not in ANTIGO:
        return os.path.join(pasta, NOVO[k])
    return os.path.join(pasta, ANTIGO[k])


def ficha(pasta):
    """Onde fica o canal.json da pasta do canal."""
    return os.path.join(pasta, NOVO["ficha"], "canal.json") if nova(pasta) else os.path.join(pasta, "canal.json")


# Regra do usuario (03/12/2026): cada app cria SO as subpastas de que precisa. Se a pasta do canal ja existe
# (feita por outro app), confere e cria apenas as que faltam e sao dependencias dele. Nunca apaga nem renomeia
# pasta de outro app.
DO_RADAR = ("ficha", "identidade", "modelo", "temas", "agenda", "audios")
DO_MODELA = ("ficha", "identidade", "modelo", "temas", "agenda", "audios", "desempenho")
# Automatc Thumbs (futuro): ficha, thumbs (e 03_Temas\T0X\02_Capa quando salvar a capa de um tema)


def criar(pasta, partes=DO_RADAR):
    """Cria (se faltar) so as subpastas 'partes' deste app + a ficha com o LEIA_PASTA.txt."""
    for k in dict.fromkeys(("ficha",) + tuple(partes)):
        os.makedirs(os.path.join(pasta, NOVO[k]), exist_ok=True)
    arq = os.path.join(pasta, NOVO["ficha"], "LEIA_PASTA.txt")
    if not os.path.exists(arq):
        with open(arq, "w", encoding="utf-8") as f:
            f.write(LEIA)

def tema_nova(pasta_tema):
    """A pasta do tema usa as 6 subpastas numeradas? (12/12/2026: todo canal, novo ou antigo, usa a MESMA estrutura)"""
    return os.path.basename(os.path.dirname(os.path.abspath(pasta_tema))) == NOVO["temas"] \
        or os.path.isdir(os.path.join(pasta_tema, TEMA["audio"]))


def tema_caminho(pasta_tema, k):
    """Caminho da subpasta do tema, SEM criar (para quem so precisa saber onde fica)."""
    if tema_nova(pasta_tema):
        return os.path.join(pasta_tema, TEMA[k])
    return {"montagem": os.path.join(pasta_tema, "montagem"),
            "cenas": os.path.join(pasta_tema, "montagem", "cenas"),
            "video_final": os.path.join(pasta_tema, "montagem", "video_final")}.get(k, pasta_tema)


def tema_sub(pasta_tema, k):
    """Subpasta do tema (01_Audio ... 06_Video_Final), criada na hora em que o app vai gravar nela."""
    p = tema_caminho(pasta_tema, k)
    os.makedirs(p, exist_ok=True)
    return p


def criar_tema(pasta_tema):
    """Nao cria nada adiantado: cada subpasta do tema (01_Audio ... 06_Video_Final) nasce so quando um app
    grava nela (tema_sub)."""
    return pasta_tema