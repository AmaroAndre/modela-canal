"""HISTORICO DE DOWNLOADS do Modela Canal (pedido do usuario em 09/12/2026).

Faz quatro coisas, iguais para qualquer canal:
 1. VIGIA: espera o download terminar e olha arquivos soltos, PASTAS recentes e ZIPs novos na pasta Downloads.
 2. CONFERE cada musica (tamanho, duracao, repetida) e casa com o titulo pedido.
 3. COPIA com seguranca para a pasta do tema (confere pela impressao digital) e so entao
 4. manda a ORIGEM para a Lixeira do Windows (da para restaurar). Nunca apaga de vez.
Tudo fica gravado em <pasta do canal>\\05_Audios\\historico_downloads.json (so o botao Limpar historico esvazia, guardando copia).
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import struct
import time
import zipfile

import canais
import pastas

AUDIO = (".wav", ".mp3")
MIN_SEG = 60          # musica com menos de 1 min nao vale (download cortado)
MIN_BYTES = 300_000   # menor que isso nao e musica inteira
ESTADOS = ("Pedido", "Chegou", "Copiado e conferido", "Repetida", "Origem na Lixeira", "Limpeza pendente", "FALHOU")


def downloads():
    return os.path.join(os.path.expanduser("~"), "Downloads")


# ---------- registro ----------
def _arq(canal):
    pc = canais.pasta_do_canal(canal)
    pasta = pastas.sub(pc, "audios")
    os.makedirs(pasta, exist_ok=True)
    return os.path.join(pasta, "historico_downloads.json")


def ler(canal):
    try:
        with open(_arq(canal), encoding="utf-8") as fh:
            return json.load(fh).get("itens") or []
    except Exception:
        return []


def registrar(canal, **item):
    """Acrescenta uma linha ao historico (nunca apaga as antigas)."""
    itens = ler(canal)
    item["quando"] = time.strftime("%d/%m/%Y %H:%M:%S")
    itens.append(item)
    arq = _arq(canal)
    tmp = arq + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"itens": itens}, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, arq)
    return item


def limpar(canal):
    """Botao Limpar historico (usuario, 10/12/2026): a tela esvazia; uma copia do que havia fica guardada ao lado."""
    arq = _arq(canal)
    n = len(ler(canal))
    if n:
        os.replace(arq, arq[:-5] + time.strftime("_limpo_%Y%m%d-%H%M%S.json"))
    return n


# ---------- vigia ----------
def _tamanho_pasta(p):
    t = 0
    for r, _, fs in os.walk(p):
        for f in fs:
            try:
                t += os.path.getsize(os.path.join(r, f))
            except OSError:
                pass
    return t


def esperar_terminar(avisar=lambda m: None, maximo=120):
    """Espera os downloads do Chrome terminarem: sem .crdownload e com os tamanhos parados por 3 s."""
    pasta = downloads()
    fim = time.time() + maximo
    ant = None
    parado = 0
    while time.time() < fim:
        try:
            nomes = os.listdir(pasta)
        except OSError:
            return True
        baixando = [n for n in nomes if n.lower().endswith((".crdownload", ".tmp", ".part"))]
        agora = (len(nomes), _tamanho_pasta(pasta))
        if not baixando and agora == ant:
            parado += 1
            if parado >= 3:
                return True
        else:
            parado = 0
            if baixando:
                avisar("Download em andamento: " + baixando[0][:60])
        ant = agora
        time.sleep(1)
    return False


def candidatos(desde, casa, avisar=lambda m: None):
    """Acha as musicas do tema recem-chegadas: soltas no Downloads, dentro de PASTAS novas e dentro de ZIPs novos.
    casa(nome_sem_extensao) -> titulo da musica do tema ou None. Retorna lista de dicts."""
    base = downloads()
    achados, extraidos = [], []

    def ver(arq, tipo, origem_pasta=None, zip_=None):
        n = os.path.basename(arq)
        if not n.lower().endswith(AUDIO):
            return
        try:
            if os.path.getmtime(arq) < desde:
                return
        except OSError:
            return
        titulo = casa(os.path.splitext(n)[0])
        if titulo:
            achados.append({"arquivo": arq, "nome": n, "titulo": titulo, "tipo": tipo,
                            "pasta_origem": origem_pasta, "zip": zip_})

    try:
        itens = os.listdir(base)
    except OSError:
        return [], []
    for n in itens:
        c = os.path.join(base, n)
        if os.path.isfile(c):
            ver(c, "solto")
            if n.lower().endswith(".zip") and os.path.getmtime(c) >= desde:
                try:
                    tmp = tempfile.mkdtemp(prefix="modela_zip_")
                    with zipfile.ZipFile(c) as z:
                        z.extractall(tmp)   # so le; o ZIP original continua no Downloads ate a copia ser conferida
                    extraidos.append(tmp)
                    for r, _, fs in os.walk(tmp):
                        for f in fs:
                            ver(os.path.join(r, f), "zip", None, c)
                except Exception as e:
                    avisar(f"Não consegui abrir o ZIP {n}: {e}")
        elif os.path.isdir(c):
            try:
                recente = max([os.path.getmtime(c)] + [os.path.getmtime(os.path.join(r, f)) for r, _, fs in os.walk(c) for f in fs] or [0])
            except ValueError:
                recente = 0
            if recente >= desde:
                for r, _, fs in os.walk(c):
                    for f in fs:
                        ver(os.path.join(r, f), "pasta", c)
    return achados, extraidos


# ---------- conferencia ----------
def sha(arq):
    h = hashlib.sha256()
    with open(arq, "rb") as fh:
        for bloco in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _duracao_wav(arq):
    """Duracao do WAV lendo o cabecalho (sem o modulo wave, que nao vem dentro do app instalado)."""
    with open(arq, "rb") as fh:
        if fh.read(4) != b"RIFF":
            raise ValueError("sem cabeçalho RIFF")
        fh.read(4)
        if fh.read(4) != b"WAVE":
            raise ValueError("não é WAVE")
        taxa_bytes = dados = None
        while True:
            cab = fh.read(8)
            if len(cab) < 8:
                break
            nome, tam = cab[:4], struct.unpack("<I", cab[4:])[0]
            if nome == b"fmt ":
                f = fh.read(tam + (tam & 1))
                taxa_bytes = struct.unpack("<I", f[8:12])[0]   # bytes por segundo
            elif nome == b"data":
                dados = tam if tam not in (0, 0xFFFFFFFF) else max(0, os.path.getsize(arq) - fh.tell())
                break
            else:
                fh.seek(tam + (tam & 1), 1)
        if not taxa_bytes or dados is None:
            raise ValueError("cabeçalho incompleto")
        return dados / float(taxa_bytes)


def conferir_audio(arq):
    """(ok, motivo, segundos). WAV: abre de verdade e le a duracao. MP3: confere o tamanho."""
    try:
        tam = os.path.getsize(arq)
    except OSError as e:
        return False, f"não consigo ler: {e}", 0
    if tam < MIN_BYTES:
        return False, f"arquivo pequeno demais ({tam // 1024} KB): download cortado?", 0
    if arq.lower().endswith(".wav"):
        try:
            seg = _duracao_wav(arq)
        except Exception as e:
            return False, f"o WAV não abre como áudio ({e})", 0
        if seg < MIN_SEG:
            return False, f"só {int(seg)} s de áudio: download cortado?", int(seg)
        return True, "", int(seg)
    return True, "", 0


# ---------- copia segura e lixeira ----------
def copiar_seguro(origem, destino_dir):
    """Copia sem sobrescrever e confere pela impressao digital. Retorna (caminho_final, mesmo_arquivo_ja_existia)."""
    os.makedirs(destino_dir, exist_ok=True)
    n = os.path.basename(origem)
    h = sha(origem)
    alvo = os.path.join(destino_dir, n)
    if os.path.exists(alvo):
        if sha(alvo) == h:
            return alvo, True   # ja esta la, igualzinho
        base, ext = os.path.splitext(n)
        i = 2
        while os.path.exists(os.path.join(destino_dir, f"{base}_{i}{ext}")):
            i += 1
        alvo = os.path.join(destino_dir, f"{base}_{i}{ext}")
    tmp = alvo + ".copiando"
    shutil.copy2(origem, tmp)
    if sha(tmp) != h:
        os.remove(tmp)
        raise ValueError("a cópia não ficou igual ao original")
    os.replace(tmp, alvo)
    return alvo, False


def _ps_lixeira(caminho, pasta):
    q = caminho.replace("'", "''")
    metodo = "DeleteDirectory" if pasta else "DeleteFile"
    cmd = ("Add-Type -AssemblyName Microsoft.VisualBasic; [Microsoft.VisualBasic.FileIO.FileSystem]::"
           f"{metodo}('{q}', 'OnlyErrorDialogs', 'SendToRecycleBin')")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return not os.path.exists(caminho), (r.stderr or "").strip()[:200]


def para_lixeira(caminho):
    """Manda arquivo ou pasta para a Lixeira do Windows (restauravel). Retorna (ok, erro)."""
    if not os.path.exists(caminho):
        return True, ""
    return _ps_lixeira(caminho, os.path.isdir(caminho))


def _sobrou_algo(pasta):
    return any(fs for _, _, fs in os.walk(pasta))


# ---------- o fluxo todo ----------
def importar(canal, tema, grupos, destino_audio, casa, copiar_extra=None, desde=None, avisar=lambda m: None):
    """grupos: [[titulo, apelidos...], ...] (as musicas do tema). destino_audio: pasta 01_Audio do tema.
    casa(nome_sem_ext) -> titulo do tema ou None. copiar_extra(lista_de_caminhos): copia extra opcional (pasta Musicas).
    Retorna dict com pedidas, copiadas, faltam, falhas e o que foi para a Lixeira."""
    desde = desde or (time.time() - 6 * 3600)
    avisar("Vigia: esperando o download terminar…")
    terminou = esperar_terminar(lambda m: avisar(m))
    achados, extraidos = candidatos(desde, casa, avisar)
    res = {"pedidas": len(grupos), "copiadas": [], "faltam": [], "falhas": [], "lixeira": [], "pendentes": [],
           "repetidas": [], "terminou": terminou}
    vistos = {}   # impressao digital -> caminho final (para achar repetidas)
    destinos_ok = []
    for a in achados:
        arq, n = a["arquivo"], a["nome"]
        ok, motivo, seg = conferir_audio(arq)
        base_reg = dict(tema=tema, titulo=a["titulo"], arquivo=n, origem=arq if a["tipo"] != "zip" else a["zip"],
                        tipo_origem=a["tipo"], segundos=seg, mb=round(os.path.getsize(arq) / 1048576, 1))
        registrar(canal, estado="Chegou", **base_reg)
        if not ok:
            registrar(canal, estado="FALHOU", motivo=motivo, **base_reg)
            res["falhas"].append(f"{n}: {motivo}")
            continue
        try:
            h = sha(arq)
            if h in vistos:
                registrar(canal, estado="Repetida", destino=vistos[h], **base_reg)
                res["repetidas"].append(n)
                a["copiado_em"] = vistos[h]
                continue
            alvo, ja = copiar_seguro(arq, destino_audio)
            vistos[h] = alvo
            registrar(canal, estado="Copiado e conferido", destino=alvo, ja_existia=ja, **base_reg)
            res["copiadas"].append(n)
            destinos_ok.append(alvo)
            a["copiado_em"] = alvo
        except Exception as e:
            registrar(canal, estado="FALHOU", motivo=str(e), **base_reg)
            res["falhas"].append(f"{n}: {e}")
    if copiar_extra and destinos_ok:
        try:
            copiar_extra(destinos_ok)
        except Exception as e:
            res["falhas"].append(f"cópia extra em Músicas: {e}")
    # LIMPEZA: so o que foi copiado e conferido (inclusive repetidas com conteudo ja guardado) vai para a Lixeira
    for a in achados:
        dest = a.get("copiado_em")
        if not dest or not os.path.exists(dest) or a["tipo"] == "zip":
            continue
        ok, erro = para_lixeira(a["arquivo"])
        if ok:
            registrar(canal, estado="Origem na Lixeira", tema=tema, arquivo=a["nome"], origem=a["arquivo"], destino=dest)
            res["lixeira"].append(a["nome"])
        else:
            registrar(canal, estado="Limpeza pendente", tema=tema, arquivo=a["nome"], origem=a["arquivo"], motivo=erro)
            res["pendentes"].append(a["nome"])
    # pastas de origem: so vao para a Lixeira se nao sobrou NENHUM arquivo dentro
    for p in sorted({a["pasta_origem"] for a in achados if a["pasta_origem"]}):
        if os.path.isdir(p) and not _sobrou_algo(p):
            ok, erro = para_lixeira(p)
            registrar(canal, estado="Origem na Lixeira" if ok else "Limpeza pendente", tema=tema,
                      arquivo=os.path.basename(p), origem=p, motivo=erro, pasta=True)
    # ZIPs: so vao para a Lixeira se TODAS as musicas de dentro que casam com o tema foram copiadas
    for z in sorted({a["zip"] for a in achados if a["zip"]}):
        dentro = [a for a in achados if a["zip"] == z]
        if all(a.get("copiado_em") for a in dentro) and os.path.exists(z):
            ok, erro = para_lixeira(z)
            registrar(canal, estado="Origem na Lixeira" if ok else "Limpeza pendente", tema=tema,
                      arquivo=os.path.basename(z), origem=z, motivo=erro)
    for tmp in extraidos:
        shutil.rmtree(tmp, ignore_errors=True)   # pasta de trabalho que o proprio app criou
    # CONFERENCIA FINAL: pedidas x que estao em 01_Audio
    try:
        existentes = [os.path.splitext(f)[0] for f in os.listdir(destino_audio) if f.lower().endswith(AUDIO)]
    except OSError:
        existentes = []
    for g in grupos:
        if not any(casa(e) == g[0] or casa(e) in g for e in existentes):
            res["faltam"].append(g[0])
    res["completo"] = not res["faltam"] and not res["falhas"]
    registrar(canal, estado="Conferência final", tema=tema, pedidas=len(grupos), faltam=res["faltam"],
              completo=res["completo"])
    return res


def pedido(canal, tema, titulos):
    for t in titulos:
        registrar(canal, estado="Pedido", tema=tema, titulo=t)


def resumo_tema(canal, tema):
    """Ultima conferencia final do tema: texto curto para a tela."""
    ult = [i for i in ler(canal) if i.get("tema") == tema and i.get("estado") == "Conferência final"]
    if not ult:
        return None
    u = ult[-1]
    if u.get("completo"):
        return f"{u['pedidas']} pedidas · {u['pedidas']} na pasta ✔ ({u['quando']})"
    return f"Áudio incompleto: faltam {len(u.get('faltam') or [])} de {u['pedidas']} ({u['quando']})"
