"""Login com Google igual ao CapCut: abre a tela do Google, a pessoa escolhe a conta/canal
e clica em Permitir. O acesso fica guardado TRANCADO dentro do perfil daquele canal.

- Sem backup: num PC novo e so conectar de novo; o perfil comeca do zero.
- Acesso caiu (senha trocada, permissao removida): o app pede permissao de novo.
- O cadastro do app no Google fica no arquivo cliente_google.json, que vai junto com o app.
"""
import json
import os

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

import cofre

AQUI = os.path.dirname(os.path.abspath(__file__))
CLIENTE = os.path.join(AQUI, "cliente_google.json")
if not os.path.exists(CLIENTE):  # atualizacao leve: o arquivo do cliente fica no programa instalado
    import sys
    CLIENTE = os.path.join(getattr(sys, "_MEIPASS", AQUI), "cliente_google.json")
ESCOPOS = ["https://www.googleapis.com/auth/youtube.readonly"]
# permissao extra, pedida SO na hora de aplicar a modelagem no canal (mudar descricao, banner, marca d'agua)
ESCOPOS_ESCRITA = ["https://www.googleapis.com/auth/youtube"]


# permissao extra, SO de leitura, pedida na aba Desempenho
ESCOPOS_ANALYTICS = ["https://www.googleapis.com/auth/yt-analytics.readonly", "https://www.googleapis.com/auth/youtube.readonly"]


# 13/12/2026, usuario: ao conectar, UMA tela so com tudo o que o app usa (ver, postar e relatorios)
ESCOPOS_TODOS = ESCOPOS + ESCOPOS_ESCRITA + ESCOPOS_ANALYTICS[:1]
FALTOU_CAIXINHA = ("ficou caixinha desmarcada na tela do Google. Tente de novo e marque TODAS antes de continuar")


class PrecisaReconectar(Exception):
    pass


def escopos_dados(cred):
    """O que a pessoa marcou MESMO na tela do Google (ela pode desmarcar caixinhas)."""
    return set(getattr(cred, "granted_scopes", None) or cred.scopes or [])


def deu_tudo(cred):
    return set(ESCOPOS_TODOS) <= escopos_dados(cred)


def cliente_pronto():
    return os.path.exists(CLIENTE)


def _navegador_login():
    """Regra do usuario (03/12/2026): o login abre SEMPRE no navegador padrao do Windows, igual nos 3 apps
    (Radar, Thumbs e Modela Canal). None = navegador padrao."""
    return None


def pedir_permissao(escopos=None):
    """Abre o navegador na tela do Google e espera o 'Permitir'. Devolve as credenciais."""
    if not cliente_pronto():
        raise PrecisaReconectar("O aplicativo ainda não foi cadastrado no Google (falta o cliente_google.json).")
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"  # caixinha desmarcada: tratamos com aviso claro, sem erro tecnico
    flow = InstalledAppFlow.from_client_secrets_file(CLIENTE, escopos or ESCOPOS)
    try:
      return flow.run_local_server(
        host="127.0.0.1", port=0, open_browser=True, timeout_seconds=300, browser=_navegador_login(),
        authorization_prompt_message="",
        prompt="consent select_account", access_type="offline",
        success_message="Pronto! Conta conectada ao Modela Canal. Pode fechar esta aba e voltar ao aplicativo.")
    except Exception as e:  # sem resposta a biblioteca quebra com erro tecnico
        if "timeout" in type(e).__name__.lower() or isinstance(e, AttributeError):
            raise ValueError("a tela do Google ficou 5 minutos sem resposta. Ela abre no seu navegador: escolha o canal, marque tudo e clique em Permitir") from None
        raise


def guardar(perfil: "cofre.Perfil", cred: Credentials, nome="google"):
    perfil.guardar_segredo(nome, cred.to_json().encode("utf-8"))


def esquecer(perfil: "cofre.Perfil"):
    """Desconecta de verdade: avisa o Google para cancelar a permissao e apaga o acesso guardado."""
    bruto = perfil.ler_segredo("google")
    if bruto:
        try:
            import requests
            info = json.loads(bruto)
            tk = info.get("refresh_token") or info.get("token")
            if tk:
                requests.post("https://oauth2.googleapis.com/revoke", data={"token": tk}, timeout=15)
        except Exception:
            pass  # sem internet: apaga aqui mesmo; o acesso pode ser tirado depois em myaccount.google.com/permissions
    for nome in ("google", "google_escrita", "google_analytics"):
        bruto = perfil.ler_segredo(nome) if nome != "google" else None
        if bruto:
            try:
                import requests
                info = json.loads(bruto)
                tk = info.get("refresh_token") or info.get("token")
                if tk:
                    requests.post("https://oauth2.googleapis.com/revoke", data={"token": tk}, timeout=15)
            except Exception:
                pass
        arq = os.path.join(perfil.pasta, nome + ".bin")
        if os.path.exists(arq):
            os.remove(arq)


def token(perfil: "cofre.Perfil"):
    """Devolve um token valido do perfil, renovando sozinho. Se nao der, pede reconexao."""
    bruto = perfil.ler_segredo("google")
    if not bruto:
        raise PrecisaReconectar("Este perfil não está conectado ao Google.")
    cred = Credentials.from_authorized_user_info(json.loads(bruto), ESCOPOS)
    if not cred.valid:
        try:
            cred.refresh(Request())
        except RefreshError:
            raise PrecisaReconectar("O acesso deste canal expirou ou foi removido. Clique em Reconectar e dê Permitir de novo.")
        guardar(perfil, cred)
    return cred.token


def token_escrita(perfil: "cofre.Perfil"):
    """Token com permissao de ALTERAR o canal (so para aplicar a modelagem). None = ainda nao autorizado."""
    bruto = perfil.ler_segredo("google_escrita")
    if not bruto:
        return None
    cred = Credentials.from_authorized_user_info(json.loads(bruto), ESCOPOS_ESCRITA)
    if not cred.valid:
        try:
            cred.refresh(Request())
        except RefreshError:
            return None
        guardar(perfil, cred, "google_escrita")
    return cred.token


def token_analytics(perfil: "cofre.Perfil"):
    """Token de leitura do YouTube Analytics. None = ainda nao autorizado."""
    bruto = perfil.ler_segredo("google_analytics")
    if not bruto:
        return None
    cred = Credentials.from_authorized_user_info(json.loads(bruto), ESCOPOS_ANALYTICS)
    if not cred.valid:
        try:
            cred.refresh(Request())
        except RefreshError:
            return None
        guardar(perfil, cred, "google_analytics")
    return cred.token
