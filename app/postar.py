r"""ROBO DE POSTAGEM, parte 1 (10/12/2026, pedido do usuario; DIRETOR_CENTRAL\PLANO_ROBO_POSTAGEM.md).

Faz pela API: longo NAO LISTADO, Short programado, capa e playlist. Depois PARA: comentario fixado, video
relacionado, tela final e post sao feitos pela pessoa no Studio (a parte 2 do robo ainda nao existe). O longo so e
programado depois de marcados o comentario, o video relacionado e as capas (V47).

Nunca envia em dobro: cada passo fica em 06_Video_Final\postagem.json; envio interrompido e procurado no canal pelo
titulo antes de repetir. Nada e enviado sem o clique da pessoa.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone

import requests

import canais
import conferencia
import producao

API = "https://www.googleapis.com/youtube/v3/"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/"
BRASILIA = timezone(timedelta(hours=-3))
PEDACO = 8 * 1024 * 1024
MANUAIS = [("comentario", "Comentário publicado e FIXADO (Studio → vídeo longo → Comentários)"),
           ("relacionado", "Short com o vídeo longo em \"Vídeo relacionado\""),
           ("capas", "Capas conferidas OLHANDO no Studio (longo e Short)"),
           ("tela_final", "Tela final do longo"),
           ("post", "Post na Comunidade, na mesma data e hora do longo")]
ANTES_DE_PROGRAMAR = ("comentario", "relacionado", "capas")


class ErroPostar(Exception):
    pass


class SemInternet(ErroPostar):
    """A internet caiu e nao voltou a tempo: o envio fica guardado e o app continua sozinho depois."""


ESPERA_REDE_S = 45 * 60  # quanto o envio espera a internet voltar antes de liberar o app para o resto


class SessaoVencida(ErroPostar):
    """O envio interrompido nao pode mais ser continuado: tem que recomecar do zero."""


# ---------------- dados do tema ----------------
def _pasta(canal, tid):
    _, t = producao._tema(canal, tid)
    pasta = t.get("pasta") or ""
    if not os.path.isdir(pasta):
        raise ErroPostar("A pasta deste tema não existe mais.")
    return pasta, t


def _arq(pasta):
    return os.path.join(producao.pastas.tema_sub(pasta, "video_final"), "postagem.json")


def ler(pasta):
    return canais.ler_json(_arq(pasta)) or {}


def _gravar(pasta, d):
    canais.gravar_json(_arq(pasta), d)


def arquivos(pasta):
    import montar_video
    arq = lambda p: p if p and os.path.isfile(p) else None
    em_pe, deit = montar_video.capas_em_pe(pasta), montar_video.capas_do_tema(pasta)
    return {"longo": arq(montar_video.saida_do_video(pasta, 0)), "short": arq(montar_video.saida_do_short(pasta)),
            "capa_longo": deit[0] if deit else None, "capa_short": em_pe[0] if em_pe else None}


def textos(pasta, tema=None):
    s = producao.alinhar_titulo(producao._ler(pasta, "seo"), tema)  # titulo do YouTube = titulo do tema no app
    return {k: s.get(k) or ("" if k != "tags" else []) for k in
            ("titulo", "descricao", "tags", "titulo_short", "descricao_short", "comentario_fixado")}


def _quando(txt):
    return datetime.strptime(str(txt).replace("T", " ")[:16], "%Y-%m-%d %H:%M").replace(tzinfo=BRASILIA)


def _virou(q, agora=None):
    """14/12/2026, usuario: os 30 min so valem no MESMO dia. Horario vencido de outro dia (ou 30 min que cairiam no dia
    seguinte) nao conta: o video vai para a proxima vaga da agenda."""
    agora = agora or datetime.now(BRASILIA)
    return q < agora + timedelta(minutes=2) and (agora + timedelta(minutes=30)).date() != q.date()


def _vaga(canal):
    try:
        import agenda
        v = agenda.primeira_vaga(canal)
        return v and v.replace(tzinfo=BRASILIA)
    except Exception:
        return None


def _para_a_proxima_vaga(canal, tid):
    """Virou o dia sem ir ao ar: o tema entra na proxima vaga e os outros da fila se encaixam depois dele."""
    import agenda
    import diario
    q = _data_da_agenda(canal, tid)
    if not q or not _virou(_quando(q)):
        return
    v = _vaga(canal)
    if not v:
        return
    try:
        agenda.mudar(canal, tid, v.strftime("%Y-%m-%d"))
        diario.anotar(f"O dia virou e o vídeo não foi ao ar: passou de {_quando(q):%d/%m %H:%M} para a próxima vaga, "
                      f"{_quando(_data_da_agenda(canal, tid)):%d/%m %H:%M}.", tid)
    except Exception as e:
        diario.erro("Agenda: não consegui passar o vídeo atrasado para a próxima vaga", e, tid)


def _passou(q, agora=None, canal=None):
    """Regra do usuario (11/12/2026): horario que ja passou vai para daqui a 30 min. Vale para longo, Short e post.
    Com canal: se o dia virou, vai para a proxima vaga (14/12/2026)."""
    agora = agora or datetime.now(BRASILIA)
    if canal and _virou(q, agora):
        q = _vaga(canal) or q
    return q if q >= agora + timedelta(minutes=2) else (agora + timedelta(minutes=30)).replace(second=0, microsecond=0)


def _hora_short(canal, q):
    """1o horario de Short da agenda a partir do horario do longo (None = a agenda nao tem horario de Short)."""
    import agenda
    d = agenda.ler(canal)
    ini = q.replace(tzinfo=None)
    return next((dt for dt, fm in agenda._slots(d, ini - timedelta(minutes=1), ini + timedelta(days=7)) if fm == "short"), None)


def _horarios(agendado, agora=None, canal=None):
    """Sugestao: o horario da agenda; se ja passou, longo = agora + 15 min e Short = agora + 30 min."""
    agora = agora or datetime.now(BRASILIA)
    try:
        q = _quando(agendado)
    except (ValueError, TypeError):
        q = None
    if q and canal and _virou(q, agora):
        q = _vaga(canal)
    if not q or q <= agora:
        q = agora + timedelta(minutes=30)
        curto = agora + timedelta(minutes=30)
    else:
        curto = (_hora_short(canal, q) if canal else None) or q
    return q.strftime("%Y-%m-%dT%H:%M"), curto.strftime("%Y-%m-%dT%H:%M")


def conferir(pasta):
    """O que impede o envio (lista vazia = pode enviar)."""
    a, s, e = arquivos(pasta), textos(pasta), []
    if not a["longo"]:
        e.append("falta o vídeo longo em 06_Video_Final")
    for f, rot in (("longo", ""), ("short", "_short")):
        if f == "short" and not a["short"]:
            continue
        if not s["titulo" + rot]:
            e.append(f"falta o título do {f} (etapa SEO)")
        elif len(s["titulo" + rot]) > 100:
            e.append(f"título do {f} passa de 100 letras")
        if not a["capa_" + f]:
            e.append(f"falta a capa do {f}")
        elif os.path.getsize(a["capa_" + f]) > 2 * 1024 * 1024:
            e.append(f"a capa do {f} passa de 2 MB")
    if conferencia.pendentes(pasta):
        e.append("a folha de quadros ainda tem erro ou não foi conferida")
    return e


def _data_da_agenda(canal, tid):
    """A data que a pessoa VE na Agenda (arrastar um video ja pronto tambem muda o envio)."""
    try:
        import agenda
        return next((x.get("quando") for x in agenda.visao(canal)["itens"]
                     if x.get("tema_id") == tid and not x.get("youtube") and not x.get("corte")), None)
    except Exception:
        return None


def situacao(canal, tid):
    pasta, t = _pasta(canal, tid)
    d = ler(pasta)
    longo, curto = _horarios(_data_da_agenda(canal, tid) or t.get("agendado_para"), canal=canal)
    # 14/12/2026: ate o longo ser PROGRAMADO vale o que a Agenda mostra hoje, nao a data de quando ele subiu. So fica a
    # data que a pessoa escreveu na tela de envio (data_manual) e a do Short que ja subiu com hora marcada.
    if not d.get("longo_programado"):
        manual = d.get("data_manual") and d.get("quando_longo") and not _virou(_quando(d["quando_longo"]))
        velhas = [] if manual and d.get("longo", {}).get("id") else ["quando_longo"]
        velhas += [] if d.get("short", {}).get("id") or not velhas else ["quando_short"]
        d = {k: v for k, v in d.items() if k not in velhas}
    a = arquivos(pasta)
    return {"estado": d, "falta": [] if d.get("longo", {}).get("id") else conferir(pasta), "textos": textos(pasta, t),
            "tem_short": bool(a["short"]), "quando_longo": d.get("quando_longo") or longo,
            "quando_short": d.get("quando_short") or curto, "manuais": MANUAIS, "antes": ANTES_DE_PROGRAMAR,
            "playlists_salvas": (canais.config_canal(canal).get("postagem") or {}), "post_chamada": chamada(canal),
            "playlists_lista": canais.config_canal(canal).get("playlists_lista")}


def anotar_data(canal, tid, escolhida, sugerida):
    """A pessoa trocou a data na tela de envio: e essa que vale. Deixou a sugerida = segue a Agenda ate programar."""
    pasta, _ = _pasta(canal, tid)
    d = ler(pasta)
    if escolhida and escolhida[:16] != str(sugerida)[:16]:
        d["data_manual"] = True
    elif d.get("longo", {}).get("id") or not d.pop("data_manual", None):
        return
    _gravar(pasta, d)


# ---------------- YouTube ----------------
class YouTube:
    def __init__(self, token, http=None):
        self.http = http or requests.Session()
        self.h = {"Authorization": "Bearer " + token}

    def _ok(self, r, o_que):
        if r.status_code >= 300:
            try:
                msg = r.json()["error"]["message"]
            except Exception:
                msg = r.text[:200]
            raise ErroPostar(f"{o_que}: o YouTube recusou ({r.status_code}) {msg}")
        return r

    def get(self, recurso, **p):
        return self._ok(self.http.get(API + recurso, params=p, headers=self.h, timeout=60), "consultar").json()

    def meu_canal(self):
        it = self.get("channels", part="id,contentDetails", mine="true").get("items") or []
        if not it:
            raise ErroPostar("a conta autorizada não tem canal")
        return it[0]["id"], it[0]["contentDetails"]["relatedPlaylists"]["uploads"]

    def recusado(self, vid):
        """Motivo de o YouTube ter recusado um video ja enviado ('length', 'duplicate'...) ou ''. Sumiu = 'sumiu'."""
        it = self.get("videos", part="status", id=vid).get("items") or []
        if not it:
            return "sumiu"
        s = it[0].get("status") or {}
        return (s.get("rejectionReason") or "outro") if s.get("uploadStatus") == "rejected" else ""

    def processado(self, vid):
        """O YouTube ja terminou de preparar o video? Antes disso o Studio nao deixa abrir a tela final (13/12/2026)."""
        it = (self.get("videos", part="status,processingDetails", id=vid).get("items") or [{}])[0]
        return (it.get("status") or {}).get("uploadStatus") == "processed" and \
            (it.get("processingDetails") or {}).get("processingStatus") != "processing"

    def dados(self, vid):
        """Situacao do video para decidir se e lixo: None = nao existe mais."""
        it = self.get("videos", part="snippet,status,processingDetails", id=vid).get("items") or []
        if not it:
            return None
        s, p, n = it[0].get("status") or {}, it[0].get("processingDetails") or {}, it[0].get("snippet") or {}
        return {"canal": n.get("channelId"), "publico": s.get("privacyStatus") == "public", "enviado": n.get("publishedAt") or "",
                "pronto": s.get("uploadStatus") == "processed" and p.get("processingStatus") != "processing"}

    def desprogramar(self, vid):
        self._ok(self.http.put(API + "videos", params={"part": "status"}, headers=self.h, timeout=60, json={
            "id": vid, "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False}}), "tirar a programação")

    def tirar_da_playlist(self, vid, pl):
        for i in self.get("playlistItems", part="id", playlistId=pl, videoId=vid).get("items") or []:
            self._ok(self.http.delete(API + "playlistItems", params={"id": i["id"]}, headers=self.h, timeout=60), "tirar da playlist")

    def apagar(self, vid):
        self._ok(self.http.delete(API + "videos", params={"id": vid}, headers=self.h, timeout=60), "apagar o vídeo incompleto")

    def trocar_link(self, vid, velho, novo):
        """O Short aponta para o longo na descricao: passa a apontar para o novo."""
        it = self.get("videos", part="snippet", id=vid).get("items") or []
        n = (it[0].get("snippet") or {}) if it else {}
        if velho not in (n.get("description") or ""):
            return
        corpo = {k: n[k] for k in ("title", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage") if n.get(k)}
        self._ok(self.http.put(API + "videos", params={"part": "snippet"}, headers=self.h, timeout=60, json={
            "id": vid, "snippet": {**corpo, "description": n["description"].replace(velho, novo)}}), "trocar o link do Short")

    def aceita_longo(self):
        """O canal pode enviar video com mais de 15 minutos? (precisa do telefone confirmado)"""
        it = self.get("channels", part="status", mine="true").get("items") or [{}]
        return (it[0].get("status") or {}).get("longUploadsStatus") in (None, "allowed", "longUploadsUnspecified")

    def playlists(self):
        r = self.get("playlists", part="snippet", mine="true", maxResults=50)
        return [{"id": i["id"], "nome": i["snippet"]["title"]} for i in r.get("items", [])]

    def achar_titulo(self, uploads, titulo):
        r = self.get("playlistItems", part="snippet", playlistId=uploads, maxResults=50)
        return next((i["snippet"]["resourceId"]["videoId"] for i in r.get("items", [])
                     if i["snippet"]["title"].strip() == titulo.strip()), None)

    def enviar(self, arquivo, corpo, avisar=lambda f: None, sessao=None, guardar=lambda url: None):
        """sessao = endereco de um envio interrompido (app fechado no meio): continua do ponto em que parou."""
        total = os.path.getsize(arquivo)
        if sessao:
            r = self.http.put(sessao, headers={**self.h, "Content-Range": f"bytes */{total}"}, timeout=60)
            if r.status_code in (200, 201):  # tinha chegado inteiro; so a resposta se perdeu
                return r.json()["id"]
            if r.status_code != 308:
                if r.status_code >= 500 or r.status_code in (401, 403, 429):
                    raise ErroPostar(f"o YouTube não respondeu sobre o envio interrompido ({r.status_code}); tento de novo depois")
                raise SessaoVencida("o envio interrompido venceu")
            faixa = r.headers.get("Range")
            self.parou = (int(faixa.split("-")[1]) + 1) / total if faixa else 0
            return self._pedacos(arquivo, total, sessao, int(faixa.split("-")[1]) + 1 if faixa else 0, avisar)
        r = self._ok(self.http.post(UPLOAD + "videos", params={"uploadType": "resumable", "part": "snippet,status"},
                                    headers={**self.h, "X-Upload-Content-Type": "video/mp4",
                                             "X-Upload-Content-Length": str(total)}, json=corpo, timeout=60), "abrir envio")
        guardar(r.headers["Location"])
        return self._pedacos(arquivo, total, r.headers["Location"], 0, avisar)

    def _pedacos(self, arquivo, total, url, ini, avisar):
        falhas, caiu = 0, 0
        with open(arquivo, "rb") as fh:
            while True:
                self.sem_rede = int((time.monotonic() - caiu) / 60) + 1 if caiu else 0
                avisar(ini / total)
                if caiu:  # a internet caiu: pergunta ate onde chegou e continua dali (sem buraco nem repeticao)
                    try:
                        r = self.http.put(url, headers={**self.h, "Content-Range": f"bytes */{total}"}, timeout=60)
                    except requests.RequestException:
                        if time.monotonic() - caiu > ESPERA_REDE_S:
                            raise SemInternet("a internet caiu no meio do envio; o app continua sozinho de onde parou quando ela voltar")
                        time.sleep(10)
                        continue
                    if r.status_code in (200, 201):
                        return r.json()["id"]
                    if r.status_code in (404, 410):
                        raise SessaoVencida("o envio interrompido venceu")
                    if r.status_code == 308:
                        faixa = r.headers.get("Range")
                        ini = int(faixa.split("-")[1]) + 1 if faixa else 0
                    caiu = 0
                    continue
                fh.seek(ini)
                bloco = fh.read(PEDACO)
                try:
                    r = self.http.put(url, data=bloco, timeout=600, headers={
                        **self.h, "Content-Range": f"bytes {ini}-{ini + len(bloco) - 1}/{total}"})
                except requests.RequestException:
                    caiu = time.monotonic()
                    continue
                if r.status_code in (200, 201):
                    return r.json()["id"]
                if r.status_code == 308:
                    faixa = r.headers.get("Range")
                    ini, falhas = (int(faixa.split("-")[1]) + 1 if faixa else 0), 0
                    continue
                if r.status_code < 500:
                    self._ok(r, "enviar o vídeo")
                falhas += 1
                if falhas > 5:
                    raise ErroPostar("o envio caiu várias vezes; clique em enviar de novo (o app não duplica)")
                time.sleep(min(30, 2 ** falhas))

    def capa(self, vid, arquivo):
        tipo = "image/png" if arquivo.lower().endswith(".png") else "image/jpeg"
        with open(arquivo, "rb") as fh:
            self._ok(self.http.post(UPLOAD + "thumbnails/set", params={"videoId": vid}, data=fh.read(),
                                    headers={**self.h, "Content-Type": tipo}, timeout=120), "enviar a capa")

    def na_playlist(self, vid, pl):
        self._ok(self.http.post(API + "playlistItems", params={"part": "snippet"}, headers=self.h, timeout=60,
                                json={"snippet": {"playlistId": pl, "resourceId": {"kind": "youtube#video", "videoId": vid}}}),
                 "pôr na playlist")

    def programar(self, vid, quando):
        self._ok(self.http.put(API + "videos", params={"part": "status"}, headers=self.h, timeout=60, json={
            "id": vid, "status": {"privacyStatus": "private", "publishAt": quando.isoformat(),
                                  "selfDeclaredMadeForKids": False}}), "programar")


    def remarcar(self, vid, status, quando):
        """Muda so a data de um video ja programado; o resto (licenca, incorporacao, aviso de IA…) volta igual."""
        fica = {k: status[k] for k in ("license", "embeddable", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia") if k in status}
        self._ok(self.http.put(API + "videos", params={"part": "status"}, headers=self.h, timeout=60, json={
            "id": vid, "status": {**fica, "privacyStatus": "private", "publishAt": quando.isoformat()}}), "mudar a data")


# ---------------- passos ----------------
def _abandonar(d, vid, nome):
    d.setdefault("recusados", []).append({"id": vid, "motivo": "envio interrompido", "f": "longo" if nome == "longo" else "short"})
    try:
        import diario
        diario.anotar(f"O envio do {nome} foi interrompido e o vídeo {vid} ficou incompleto no YouTube (nunca termina de "
                      "processar). Envio o arquivo de novo e, quando o novo estiver inteiro, apago o incompleto.")
    except Exception:
        pass


def _um_video(yt, pasta, d, f, corpo, capa, playlist, uploads, avisar):
    v = d.setdefault(f, {})
    nome = "longo" if f == "longo" else "Short"
    titulo = corpo["snippet"]["title"]
    if not v.get("id"):
        achado = yt.achar_titulo(uploads, titulo)
        if achado in [x["id"] for x in d.get("recusados") or []]:  # o que o YouTube recusou nao conta como repetido
            achado = None
        if achado and v.get("enviando") and not v.get("sessao") and not yt.processado(achado):
            # 13/12/2026 (Faithful): o app foi fechado no meio do envio e o video incompleto era dado como enviado;
            # ele fica "processando" para sempre. Incompleto nao conta: envia o arquivo de novo.
            _abandonar(d, achado, nome)
            achado = None
        if achado and not v.get("enviando"):
            raise ErroPostar(f"já existe no canal um vídeo com o título do {nome}: https://youtu.be/{achado}. Nada foi enviado")
        if achado and not v.get("sessao"):
            v["id"] = achado
        else:
            v["enviando"] = True
            mb = os.path.getsize(corpo["arquivo"]) / 1048576
            _gravar(pasta, d)
            yt.parou = None
            recomecou = bool(d.get("recusados"))

            def frase(x):
                if getattr(yt, "sem_rede", 0):
                    ini = f"Sem internet há {yt.sem_rede} min. O envio continua sozinho quando ela voltar: "
                elif yt.parou is not None:
                    ini = f"O envio foi interrompido em {mb * yt.parou:.0f} MB e está continuando. Enviando o {nome}: "
                else:
                    ini = f"Enviando o {nome}" + (" de novo, do começo: " if recomecou else ": ")
                return ini + f"{mb * x:.0f} de {mb:.0f} MB"
            manda = lambda **k: yt.enviar(corpo["arquivo"], {k2: corpo[k2] for k2 in ("snippet", "status")},
                                          lambda x: avisar(x, frase(x)), **k)

            def guardar(url):
                v["sessao"] = url
                _gravar(pasta, d)
            try:
                v["id"] = manda(sessao=v.get("sessao"), guardar=guardar)
            except SessaoVencida:
                v.pop("sessao", None)
                recomecou = True
                if achado:
                    _abandonar(d, achado, nome)
                _gravar(pasta, d)
                v["id"] = manda(guardar=guardar)
        v.pop("enviando", None)
        v.pop("sessao", None)
        _gravar(pasta, d)
    for passo, fazer in (("capa", lambda: yt.capa(v["id"], capa)),
                         ("playlist", (lambda: yt.na_playlist(v["id"], playlist)) if playlist else None)):
        if fazer and not v.get(passo):
            try:
                fazer()
                v[passo] = True
                v.pop("erro_" + passo, None)
            except ErroPostar as e:  # o video ja subiu: o passo fica pendente e o resto continua
                v["erro_" + passo] = str(e)
            _gravar(pasta, d)


def _corpo(arquivo, titulo, descricao, tags, status):
    boas, total = [], 0
    for t in tags:
        total += len(t) + 3
        if total > 480:
            break
        boas.append(t)
    limpo = lambda x: x.replace("<", "").replace(">", "")
    return {"arquivo": arquivo,
            "snippet": {"title": limpo(titulo), "description": limpo(descricao), "tags": boas, "categoryId": "22"},
            "status": {**status, "selfDeclaredMadeForKids": False}}


def enviar(yt, canal, tid, quando_short, quando_longo, playlist="", playlist_short="", avisar=lambda p, m: None):
    pasta, t = _pasta(canal, tid)
    d = ler(pasta)
    falta = [] if d.get("longo", {}).get("id") else conferir(pasta)
    if falta:
        raise ErroPostar("Não enviei: " + "; ".join(falta))
    a, s = arquivos(pasta), textos(pasta, t)
    if t.get("sem_short"):  # o usuario tirou o Short deste tema
        a["short"] = None
    limite = datetime.now(BRASILIA) + timedelta(minutes=2)
    ql = _quando(quando_longo)
    qs = _quando(quando_short) if a["short"] else None
    if ql < limite and not d.get("longo", {}).get("id"):
        ql = _passou(ql, canal=canal)
        quando_longo = ql.strftime("%Y-%m-%dT%H:%M")
    if qs and qs < limite and not d.get("short", {}).get("id"):
        qs = (_hora_short(canal, ql) or ql) if _virou(qs) else _passou(qs)
        quando_short = qs.strftime("%Y-%m-%dT%H:%M")
    meu, uploads = yt.meu_canal()
    if meu != canal:
        raise ErroPostar("a conta autorizada é de OUTRO canal. Nada foi enviado")
    d["quando_longo"], d["quando_short"] = quando_longo[:16], quando_short[:16]
    _gravar(pasta, d)
    canais.gravar_config_canal(canal, {"postagem": {"playlist": playlist, "playlist_short": playlist_short}})
    _um_video(yt, pasta, d, "longo", _corpo(a["longo"], s["titulo"], s["descricao"], s["tags"], {"privacyStatus": "unlisted"}),
              a["capa_longo"], playlist, uploads, lambda x, m: avisar(5 + x * 75, m))
    if a["short"]:
        desc = (s["descricao_short"] + f"\n\nVídeo completo: https://youtu.be/{d['longo']['id']}").strip()
        _um_video(yt, pasta, d, "short",
                  _corpo(a["short"], s["titulo_short"], desc, s["tags"],
                         {"privacyStatus": "private", "publishAt": qs.isoformat() if qs else None}),
                  a["capa_short"], playlist_short, uploads, lambda x, m: avisar(80 + x * 18, m))
    avisar(100, "Vídeo enviado. Fazendo os passos do Studio…")
    return d


def marcar(canal, tid, passo, feito):
    pasta, _ = _pasta(canal, tid)
    d = ler(pasta)
    if passo not in [k for k, _ in MANUAIS]:
        raise ErroPostar("passo desconhecido")
    d.setdefault("manuais", {})[passo] = bool(feito)
    d.setdefault("robo", {}).pop(passo, None)
    d.setdefault("pendentes", {}).pop(passo, None)
    if passo == "post":
        d.pop("post_mudar", None)
    _gravar(pasta, d)
    return situacao(canal, tid)


def auto_ligada(canal):
    """Caixa "Postagem automatica" (📦 Produzidos): ligada ate a pessoa desmarcar."""
    return canais.config_canal(canal).get("postagem_auto", True) is not False


def definir_auto(canal, ligada):
    canais.gravar_config_canal(canal, {"postagem_auto": bool(ligada)})
    return {"auto": auto_ligada(canal)}


CHAMADA_PADRAO = "Assista agora: {link}\nDeixe seu comentário."
CHAMADAS = {"en": "Watch now: {link}\nLeave your comment.", "es": "Míralo ahora: {link}\nDeja tu comentario.",
            "fr": "Regardez maintenant : {link}\nLaissez votre commentaire.", "de": "Jetzt ansehen: {link}\nSchreib einen Kommentar.",
            "it": "Guarda ora: {link}\nLascia un commento."}


def chamada(canal):
    import idioma
    return canais.config_canal(canal).get("post_chamada") or CHAMADAS.get(idioma.base(idioma.do_canal(canal)), CHAMADA_PADRAO)


def texto_post(canal, tid, link):
    """1a frase da descricao + frase da capa + a chamada do canal (editavel na tela de postagem)."""
    pasta, t = _pasta(canal, tid)
    frase = textos(pasta, t)["descricao"].strip().split("\n")[0].split(". ")[0].strip().rstrip(".") + "."
    capa = (t.get("frase_capa") or "").strip()
    return "\n".join(x for x in (frase, f'"{capa}"' if capa else "", chamada(canal).replace("{link}", link)) if x)


def imagem_quadrada(capa, destino):
    """Capa inteira no meio de um quadrado, com o fundo desfocado (o post corta em quadrado)."""
    import subprocess
    import base
    r = subprocess.run([base.FFMPEG, "-y", "-v", "error", "-i", capa, "-filter_complex",
                        "[0]split[a][b];[a]scale=1280:1280:force_original_aspect_ratio=increase,crop=1280:1280,boxblur=30[f];"
                        "[b]scale=1280:1280:force_original_aspect_ratio=decrease[g];[f][g]overlay=(W-w)/2:(H-h)/2",
                        "-frames:v", "1", "-q:v", "2", destino], capture_output=True, creationflags=base.SEM_JANELA)
    if r.returncode or not os.path.isfile(destino):
        raise ErroPostar("não consegui montar a imagem quadrada do post")
    return destino


def dados_studio(canal, tid, playlist_nome=""):
    pasta, t = _pasta(canal, tid)
    d, a, s = ler(pasta), arquivos(pasta), textos(pasta, t)
    return pasta, d, {"canal": canal, "canal_nome": (canais.ficha(canal) or {}).get("nome", ""), "longo": (d.get("longo") or {}).get("id"), "short": (d.get("short") or {}).get("id"),
                      "titulo": s["titulo"], "comentario": s["comentario_fixado"], "capa_short": a["capa_short"],
                      "playlist_nome": playlist_nome,
                      "fotos": os.path.join(producao.pastas.tema_sub(pasta, "video_final"), "postagem_fotos")}


PROCESSANDO = "o YouTube ainda está preparando o vídeo; o app termina sozinho depois"


def _processado(yt, vid):
    try:
        return yt.processado(vid)
    except Exception:
        return True  # sem resposta: tenta como sempre


def robo_studio(yt, canal, tid, avisar=lambda p, m: None, rodar=None):
    """Parte 2: faz no Studio o que falta e marca. Devolve {passo: erro} do que ficou pendente."""
    import studio_robo
    nome = (escolher_playlists(yt, canal, tid)["longo"] or {}).get("nome", "")  # a do TEMA, nao uma fixa do canal
    pasta, d, x = dados_studio(canal, tid, nome)
    if not x["longo"]:
        raise ErroPostar("o longo ainda não foi enviado")
    if d.get("post_mudar") and not (d.get("manuais") or {}).get("post"):  # ja existe: so muda a data dele (14/12/2026)
        def guardar(pm):
            e = ler(pasta)
            e["post_mudar"] = pm
            _gravar(pasta, e)
        x.update(post_quando=d["quando_longo"], post_mudar=d["post_mudar"], guardar=guardar)
    elif d.get("longo_programado") and not (d.get("manuais") or {}).get("post"):
        x["post_quando"] = d["quando_longo"]
        x["post_texto"] = texto_post(canal, tid, f"https://youtu.be/{x['longo']}")
        os.makedirs(x["fotos"], exist_ok=True)
        x["post_imagem"] = imagem_quadrada(arquivos(pasta)["capa_longo"], os.path.join(x["fotos"], "post_quadrado.jpg"))

    def gravar(passo, ok, erro):
        d = ler(pasta)
        d.setdefault("manuais", {})[passo] = ok
        d.setdefault("robo", {})[passo] = ok
        d.setdefault("pendentes", {}).pop(passo, None)
        if passo == "post" and ok:
            d.pop("post_mudar", None)
        if erro:
            d["pendentes"][passo] = erro
        _gravar(pasta, d)
        try:
            import diario
            diario.anotar(f"Postagem, {passo.replace('_', ' ')}: " + ("feito pelo robô" if ok else "FALHOU: " + erro), tid)
        except Exception:
            pass

    feitos = dict(d.get("manuais") or {})
    if feitos.get("tela_final") or _processado(yt, x["longo"]):
        return (rodar or studio_robo.rodar)(x, feitos, avisar, gravar=gravar)
    # ainda processando: faz o resto agora; a tela final fica para o vigia do app (servidor._terminar_studio)
    pend = (rodar or studio_robo.rodar)(x, {**feitos, "tela_final": True}, avisar, gravar=gravar)
    d = ler(pasta)
    d.setdefault("pendentes", {})["tela_final"] = PROCESSANDO
    _gravar(pasta, d)
    return {**pend, "tela_final": PROCESSANDO}


def escolher_playlists(yt, canal, tid, chat_json=None):
    """Playlist de cada video escolhida pelo TITULO e pelo conteudo (12/12/2026, usuario), para qualquer nicho: a IA le
    o titulo e os nomes das playlists do canal e escolhe a que combina (assunto, momento do dia, serie, formato Short
    ou longo). Nada de nome de tema ou de playlist fixo no codigo. Guarda a escolha no tema (postagem.json) e a reaproveita.
    Devolve {"longo": {"id","nome"}, "short": {"id","nome"}} (id vazio = nenhuma serve; nunca chuta)."""
    pasta, t = _pasta(canal, tid)
    d = ler(pasta)
    if d.get("playlists_tema"):
        return d["playlists_tema"]
    lista = yt.playlists()
    s = textos(pasta)
    r = {"longo": {"id": "", "nome": ""}, "short": {"id": "", "nome": ""}}
    if lista:
        try:
            if chat_json is None:
                import ia
                chat_json = ia.chat_json
            a = arquivos(pasta)
            pede = ("Escolha a playlist certa do canal para cada vídeo, lendo o TÍTULO e o assunto de cada um. "
                    "Combine o assunto, o momento do dia/ocasião, a série e o formato (vídeo longo ou Short; se houver playlist "
                    "própria de Shorts do mesmo assunto, o Short vai nela). Nunca escolha playlist de outro assunto ou "
                    "ocasião só porque é parecida na forma. Se nenhuma combina de verdade, devolva vazio.\n"
                    f"Vídeo longo: {s['titulo']}\nShort: {s['titulo_short'] or '(não tem)'}\n"
                    f"Tema: {t.get('titulo', '')}\nPlaylists do canal (número: nome):\n"
                    + "\n".join(f"{i}: {p['nome']}" for i, p in enumerate(lista))
                    + '\nResponda só JSON: {"longo": número ou null, "short": número ou null}')
            j = chat_json(pede) or {}
            for k, ok in (("longo", True), ("short", bool(a["short"]))):
                n = j.get(k)
                if ok and isinstance(n, int) and 0 <= n < len(lista):
                    r[k] = lista[n]
        except Exception as e:
            import diario
            diario.erro("Playlist: não consegui escolher pela IA", e, tid)
    d = ler(pasta)
    d["playlists_tema"] = r
    _gravar(pasta, d)
    try:
        import diario
        diario.anotar(f"Playlists escolhidas pelo título: longo = {r['longo']['nome'] or 'nenhuma combina'}; Short = {r['short']['nome'] or 'nenhuma combina'}.", tid)
    except Exception:
        pass
    return r


CONFIRMAR = ("o YouTube ainda não liberou este canal para vídeo com mais de 15 minutos e capa própria. Entre em "
             "📦 Produzidos, clique em Autorizar tudo agora e confirme o telefone deste canal (só uma vez)")


def _conferir_envio(yt, canal, tid):
    """13/12/2026 (Faithful): canal sem telefone confirmado recusa video longo. Confere ANTES de enviar e, se um video
    ja enviado foi recusado, limpa o registro para enviar de novo."""
    pasta, _ = _pasta(canal, tid)
    d = ler(pasta)
    if d.get("longo_programado"):
        return
    vid = (d.get("longo") or {}).get("id")
    if vid:
        por = yt.recusado(vid)
        if not por:
            conferir_preso(yt, canal, tid)
            return
        import diario
        diario.anotar(f"O YouTube recusou o vídeo enviado ({por}): vou enviar de novo.", tid)
        _trocar_longo(pasta, d, por)
    if not yt.aceita_longo():
        canais.gravar_config_canal(canal, {"telefone_confirmado": False})
        import motor
        a = arquivos(pasta)["longo"]
        if a and motor.medir(a)["dur"] > 900:
            raise ErroPostar(CONFIRMAR)


PRESO_H = 3  # horas "processando" depois de enviado: o normal sao minutos
LIXO_MSG = "O vídeo anterior ({}) não servia mais"


def _trocar_longo(pasta, d, por):
    """O longo enviado nao serve: vai para a lista do que sera excluido e o tema volta a "falta enviar"."""
    d.setdefault("recusados", []).append({"id": d["longo"]["id"], "motivo": por, "f": "longo",
                                          "post": bool((d.get("manuais") or {}).get("post"))})
    d["longo"] = {}
    for k in ("manuais", "robo", "pendentes", "longo_programado"):
        d.pop(k, None)
    _gravar(pasta, d)


def conferir_preso(yt, canal, tid):
    """Video que chegou mas nunca termina de processar (Faithful, 13/12/2026). Passou de PRESO_H: tira a programacao dele e
    deixa o tema pronto para enviar de novo. So uma vez por tema; na segunda, avisa. Devolve True se vai reenviar."""
    import diario
    pasta, _ = _pasta(canal, tid)
    d = ler(pasta)
    vid = (d.get("longo") or {}).get("id")
    x = yt.dados(vid) if vid else None
    if not x or x["pronto"] or x["publico"] or x["canal"] != canal or not x["enviado"]:
        return False
    if datetime.now(timezone.utc) - datetime.fromisoformat(x["enviado"].replace("Z", "+00:00")) < timedelta(hours=PRESO_H):
        return False
    if d.get("ja_reenviou"):
        if not d.get("avisou_preso"):
            d["avisou_preso"] = True
            _gravar(pasta, d)
            diario.anotar(f"O vídeo {vid} também ficou preso em \"processando\". Não envio pela terceira vez: confira no Studio.", tid)
        return False
    if not arquivos(pasta)["longo"]:
        return False
    yt.desprogramar(vid)  # para o incompleto nao ir ao ar no horario
    d["ja_reenviou"] = True
    diario.anotar(f"O vídeo {vid} está há mais de {PRESO_H} horas em \"processando\": ficou incompleto. Envio de novo e apago esse.", tid)
    _trocar_longo(pasta, d, "preso")
    return True


def tem_lixo(canal):
    import temas
    return [t["id"] for t in temas.ler(canal)["temas"] if t.get("pasta") and ler(t["pasta"]).get("recusados")]


def limpar(yt, canal, tid, apagar_posts=None):
    """13/12/2026 (usuario): reenviou por erro -> o video anterior e qualquer rastro dele que nao sirva e excluido.
    So apaga video que ESTE app enviou e trocou, deste canal, que nao esta publico, e so depois que o novo esta inteiro."""
    import diario
    pasta, _ = _pasta(canal, tid)
    d, ficam = ler(pasta), []
    for x in d.get("recusados") or []:
        vid, f = x["id"], x.get("f") or "longo"
        novo = (d.get(f) or {}).get("id")
        if vid in [(d.get(k) or {}).get("id") for k in ("longo", "short")]:
            continue  # e o video em uso: nunca apaga
        ficam.append(x)
        try:
            if x.get("post"):  # o post programado levaria as pessoas a um video que nao existe
                if not apagar_posts:
                    continue
                apagar_posts(vid)
                x.pop("post")
                diario.anotar(LIXO_MSG.format(vid) + ": post da Comunidade excluído.", tid)
            if not novo or not yt.processado(novo):
                continue
            v = yt.dados(vid)
            if v:
                if v["canal"] != canal or v["publico"] or (v["pronto"] and x.get("motivo") != "preso"):
                    if not x.get("avisou"):
                        x["avisou"] = True
                        diario.anotar(f"O vídeo {vid} foi trocado por {novo}, mas está público ou inteiro: não apago sozinho. "
                                      "Confira no Studio.", tid)
                    continue
                for pl in {(d.get("playlists_tema") or {}).get(k, {}).get("id") for k in ("longo", "short")} - {None, ""}:
                    yt.tirar_da_playlist(vid, pl)
            curto = (d.get("short") or {}).get("id")
            if f == "longo" and curto:
                yt.trocar_link(curto, vid, novo)
            if v:
                yt.apagar(vid)
                diario.anotar(LIXO_MSG.format(vid) + f": excluído do YouTube. O certo é {novo}.", tid)
            ficam.remove(x)
        except Exception as e:
            diario.erro(f"Não consegui excluir o vídeo anterior {vid}; tento de novo depois", e, tid)
    atual = ler(pasta)
    if ficam:
        atual["recusados"] = ficam
    else:
        atual.pop("recusados", None)
    _gravar(pasta, atual)
    return not ficam


def _faltas(pend):
    return "; ".join(dict(MANUAIS)[k] + (f" ({PROCESSANDO})" if e == PROCESSANDO else "") for k, e in pend.items())


def marcar_retomar(canal, tid, sim):
    """Envio pedido no botao: se o app ou o PC cair no meio, a marca fica e ele continua sozinho ao abrir."""
    pasta, _ = _pasta(canal, tid)
    d = ler(pasta)
    if sim:
        d["retomar"] = True
    elif not d.pop("retomar", None):
        return
    _gravar(pasta, d)


def para_retomar(canal):
    import temas
    out = []
    for t in temas.ler(canal)["temas"]:
        if t.get("pasta") and ler(t["pasta"]).get("retomar"):
            out.append(t["id"])
    return out


ler_programados = None  # o servidor poe aqui a leitura dos videos programados no YouTube


def _agenda_em_dia(canal, tid):
    """Antes de marcar a data, le o que ja esta programado no canal: nunca 2 videos na mesma vaga (14/12/2026)."""
    try:
        if ler_programados:
            ler_programados(canal)
    except Exception as e:
        import diario
        diario.erro("Agenda: não consegui ler os programados do YouTube antes de marcar a data; uso a última leitura", e)
    _para_a_proxima_vaga(canal, tid)


def completa(yt, canal, tid, avisar=lambda p, m: None, rodar=None):
    """Postagem inteira: envio (API), passos do Studio (robo) e programacao do longo. Devolve a frase do resultado."""
    _conferir_envio(yt, canal, tid)
    if not ler(_pasta(canal, tid)[0]).get("longo_programado"):
        _agenda_em_dia(canal, tid)
    s = situacao(canal, tid)
    if s["estado"].get("longo_programado"):
        pend = robo_studio(yt, canal, tid, avisar, rodar)
        return "Longo programado." + (" Falta fazer: " + _faltas(pend) if pend else " Tudo feito." + _arquivar(canal, tid))
    pl = escolher_playlists(yt, canal, tid)
    enviar(yt, canal, tid, s["quando_short"], s["quando_longo"], pl["longo"]["id"], pl["short"]["id"],
           lambda p, m: avisar(p * 0.6, m))
    if "permissions to upload and set custom" in str((ler(_pasta(canal, tid)[0]).get("longo") or {}).get("erro_capa")):
        canais.gravar_config_canal(canal, {"telefone_confirmado": False})
        raise ErroPostar(CONFIRMAR)
    canais.gravar_config_canal(canal, {"telefone_confirmado": True})
    pend = robo_studio(yt, canal, tid, lambda p, m: avisar(60 + p * 0.35, m), rodar)
    falta = [dict(MANUAIS)[k] for k in ANTES_DE_PROGRAMAR if k in pend]
    if falta:
        return "Enviado, mas o longo NÃO foi programado. Falta: " + "; ".join(falta)
    _agenda_em_dia(canal, tid)
    q = situacao(canal, tid)["quando_longo"]
    if _quando(q) < datetime.now(BRASILIA) + timedelta(minutes=3):  # o envio demorou e o horario passou
        q = _horarios(q, datetime.now(BRASILIA) + timedelta(minutes=1), canal)[0]  # hoje: daqui a 30 min; virou o dia: proxima vaga
    programar_longo(yt, canal, tid, q)
    avisar(96, "Programando o post da Comunidade…")
    d = ler(_pasta(canal, tid)[0])
    feitos = d.get("manuais") or {}
    pend2 = robo_studio(yt, canal, tid, lambda p, m: avisar(96 + p * 0.04, m), rodar) if not feitos.get("post") else {}
    feitos = ler(_pasta(canal, tid)[0]).get("manuais") or {}  # o adiado na 1a passada pode ter sido feito na 2a (14/12/2026)
    resto = {k: e for k, e in {**pend, **pend2}.items() if not feitos.get(k)}
    return "Longo programado." + (" Falta fazer: " + _faltas(resto) if resto else " Tudo feito." + _arquivar(canal, tid))


def _arquivar(canal, tid):
    """Tudo postado: os arquivos pesados vao para Musicas/Imagens/Videos (producao.arquivar_tema). Falhou = fica onde esta."""
    try:
        m = producao.arquivar_tema(canal, tid)
    except Exception as e:
        return f" Não consegui guardar os arquivos do tema ({e}); ela continua em C:\\Modela_Trabalho."
    return (" " + m) if m else ""


def programar_longo(yt, canal, tid, quando):
    pasta, _ = _pasta(canal, tid)
    d = ler(pasta)
    vid = d.get("longo", {}).get("id")
    if not vid:
        raise ErroPostar("o longo ainda não foi enviado")
    nao = [k for k in ANTES_DE_PROGRAMAR if not d.get("manuais", {}).get(k)
           and not (k == "relacionado" and not d.get("short", {}).get("id"))]
    if nao:
        raise ErroPostar("antes de programar, marque: " + "; ".join(dict(MANUAIS)[k] for k in nao))
    q = _passou(_quando(quando), canal=canal)
    quando = q.strftime("%Y-%m-%dT%H:%M")
    if yt.meu_canal()[0] != canal:
        raise ErroPostar("a conta autorizada é de OUTRO canal")
    yt.programar(vid, q)
    d["quando_longo"] = quando[:16]
    d["longo_programado"] = True
    _gravar(pasta, d)
    return situacao(canal, tid)
