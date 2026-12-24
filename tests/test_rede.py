import datetime as dt

import pytest
import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import AuthorityInformationAccessOID, NameOID

from fogo_perto import rede


def _cert(nome, chave, emissor_nome, chave_emissor, aia=None, ca=False):
    agora = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    b = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nome)]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, emissor_nome)]))
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora)
        .not_valid_after(agora + dt.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    )
    if aia:
        b = b.add_extension(x509.AuthorityInformationAccess([
            x509.AccessDescription(AuthorityInformationAccessOID.CA_ISSUERS, x509.UniformResourceIdentifier(aia))]), critical=False)
    return b.sign(chave_emissor, hashes.SHA256())


def test_busca_intermediarios_pelo_aia():
    raiz_k, inter_k, folha_k = (ec.generate_private_key(ec.SECP256R1()) for _ in range(3))
    raiz = _cert("Raiz", raiz_k, "Raiz", raiz_k, ca=True)
    inter = _cert("Intermediaria", inter_k, "Raiz", raiz_k, aia="http://exemplo.test/raiz.cer", ca=True)
    folha = _cert("servidor.test", folha_k, "Intermediaria", inter_k, aia="http://exemplo.test/inter.cer")
    arquivos = {
        "http://exemplo.test/inter.cer": inter.public_bytes(serialization.Encoding.DER),
        "http://exemplo.test/raiz.cer": raiz.public_bytes(serialization.Encoding.PEM),
    }
    pem = folha.public_bytes(serialization.Encoding.PEM)
    extras = rede.intermediarios(pem, baixar=arquivos.__getitem__)
    nomes = [x509.load_pem_x509_certificate(e).subject.rfc4514_string() for e in extras]
    assert nomes == ["CN=Intermediaria", "CN=Raiz"]  # para na raiz autoassinada


def test_sem_aia_nao_busca_nada():
    k = ec.generate_private_key(ec.SECP256R1())
    c = _cert("solto", k, "outro", k)
    assert rede.intermediarios(c.public_bytes(serialization.Encoding.PEM), baixar=lambda u: pytest.fail("não devia baixar")) == []


def test_outros_erros_de_ssl_nao_sao_tratados(monkeypatch):
    def falha(url, **kw):
        raise requests.exceptions.SSLError("certificate has expired")

    monkeypatch.setattr(rede.requests, "get", falha)
    with pytest.raises(requests.exceptions.SSLError, match="expired"):
        rede.get("https://exemplo.test/")


def test_cadeia_incompleta_tenta_de_novo_com_o_pacote(monkeypatch):
    chamadas = []

    def get(url, **kw):
        chamadas.append(kw.get("verify", True))
        if len(chamadas) == 1:
            raise requests.exceptions.SSLError("[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate")
        return "ok"

    monkeypatch.setattr(rede.requests, "get", get)
    monkeypatch.setattr(rede, "_pacote_para", lambda host: f"/tmp/pacote-{host}.pem")
    assert rede.get("https://geoserver.exemplo.test/x") == "ok"
    assert chamadas == [True, "/tmp/pacote-geoserver.exemplo.test.pem"]  # nunca verify=False


def test_aia_em_pacote_pkcs7():
    from cryptography.hazmat.primitives.serialization import pkcs7

    raiz_k, inter_k, folha_k = (ec.generate_private_key(ec.SECP256R1()) for _ in range(3))
    raiz = _cert("Raiz", raiz_k, "Raiz", raiz_k, ca=True)
    inter = _cert("Intermediaria", inter_k, "Raiz", raiz_k, ca=True)
    folha = _cert("servidor.test", folha_k, "Intermediaria", inter_k, aia="http://exemplo.test/cadeia.p7c")
    pacote = pkcs7.serialize_certificates([raiz, inter], serialization.Encoding.DER)
    extras = rede.intermediarios(folha.public_bytes(serialization.Encoding.PEM), baixar={"http://exemplo.test/cadeia.p7c": pacote}.__getitem__)
    nomes = sorted(x509.load_pem_x509_certificate(e).subject.rfc4514_string() for e in extras)
    assert nomes == ["CN=Intermediaria", "CN=Raiz"]
