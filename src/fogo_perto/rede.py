"""Downloads com a verificação de certificado sempre ligada.

Alguns servidores públicos mandam só o próprio certificado, sem o intermediário que liga ele a
uma autoridade conhecida. O navegador busca esse intermediário sozinho, pelo endereço que vem no
próprio certificado (o campo AIA, "CA Issuers"); o Python não busca, e a conexão falha com
"unable to get local issuer certificate". Foi o que aconteceu com o GeoServer da Funai no
Streamlit Community Cloud em 24/12/2026.

Aqui, quando esse erro acontece, o programa faz o mesmo que o navegador: lê o certificado do
servidor, baixa o intermediário pelo endereço AIA (até 3 níveis) e tenta de novo, verificando a
cadeia inteira contra as autoridades do certifi. Se a cadeia não fechar numa autoridade
conhecida, a conexão continua falhando. A verificação nunca é desligada.
"""

from __future__ import annotations

import logging
import ssl
import tempfile
from urllib.parse import urlparse

import certifi
import requests

log = logging.getLogger(__name__)

USER_AGENT = "fogo-perto/0.1 (+https://github.com/juarezalves/fogo-perto)"
_PACOTES: dict[str, str] = {}  # host -> arquivo com certifi + intermediários


def _para_pems(conteudo: bytes) -> list[bytes]:
    """Certificados de um arquivo AIA: DER, PEM ou um pacote PKCS#7 (.p7c), que é o formato de
    algumas autoridades, como a do certificado da Funai."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding, pkcs7

    for carregar in (
        lambda c: [x509.load_pem_x509_certificate(c)],
        lambda c: [x509.load_der_x509_certificate(c)],
        pkcs7.load_der_pkcs7_certificates,
        pkcs7.load_pem_pkcs7_certificates,
    ):
        try:
            certs = carregar(conteudo)
        except ValueError:
            continue
        if certs:
            return [c.public_bytes(Encoding.PEM) for c in certs]
    raise ValueError("arquivo AIA em formato desconhecido")


def _enderecos_aia(pem: bytes) -> list[str]:
    from cryptography import x509
    from cryptography.x509.oid import AuthorityInformationAccessOID, ExtensionOID

    cert = x509.load_pem_x509_certificate(pem)
    if cert.issuer == cert.subject:
        return []  # autoassinado: é uma raiz, não há mais o que buscar
    try:
        aia = cert.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_INFORMATION_ACCESS).value
    except x509.ExtensionNotFound:
        return []
    return [d.access_location.value for d in aia if d.access_method == AuthorityInformationAccessOID.CA_ISSUERS]


def intermediarios(pem_servidor: bytes, baixar=None, niveis: int = 3) -> list[bytes]:
    """Certificados intermediários, buscados pelo AIA a partir do certificado do servidor."""
    from cryptography import x509

    baixar = baixar or (lambda u: requests.get(u, timeout=30, headers={"User-Agent": USER_AGENT}).content)
    out: list[bytes] = []
    atual = pem_servidor
    for _ in range(niveis):
        urls = _enderecos_aia(atual)
        if not urls:
            break
        emissor = x509.load_pem_x509_certificate(atual).issuer
        novos = _para_pems(baixar(urls[0]))
        out += novos
        # Segue pelo certificado do emissor (num pacote PKCS#7 pode vir mais de um).
        atual = next((p for p in novos if x509.load_pem_x509_certificate(p).subject == emissor), novos[0])
    return out


def _pacote_para(host: str, porta: int = 443) -> str:
    if host in _PACOTES:
        return _PACOTES[host]
    # Só lê o certificado que o servidor apresenta; quem valida é a nova tentativa, com a
    # cadeia completa.
    pem = ssl.get_server_certificate((host, porta), timeout=30).encode()
    extras = intermediarios(pem)
    if not extras:
        raise requests.exceptions.SSLError(f"{host}: certificado sem endereço do intermediário (AIA)")
    with open(certifi.where(), "rb") as fh:
        base = fh.read()
    with tempfile.NamedTemporaryFile(prefix="fogo-perto-ca-", suffix=".pem", delete=False) as arq:
        arq.write(base + b"\n" + b"\n".join(extras))
    _PACOTES[host] = arq.name
    log.info("%s: cadeia completada com %d intermediário(s) via AIA", host, len(extras))
    return arq.name


def get(url: str, timeout: float = 60.0, **kwargs) -> requests.Response:
    kwargs.setdefault("headers", {"User-Agent": USER_AGENT})
    try:
        return requests.get(url, timeout=timeout, **kwargs)
    except requests.exceptions.SSLError as exc:
        if "unable to get local issuer certificate" not in str(exc):
            raise
        host = urlparse(url).hostname or ""
        log.info("%s não mandou a cadeia completa; buscando o intermediário pelo AIA", host)
        return requests.get(url, timeout=timeout, verify=_pacote_para(host), **kwargs)
