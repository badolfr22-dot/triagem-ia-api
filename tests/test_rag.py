from types import SimpleNamespace

import pytest

from app import database, rag
from avaliacao.avaliar import avaliar

DOCUMENTO = """# Loja

## Entrega
Entregamos no Centro. A taxa é de R$ 5,00.

## Pagamento
Aceitamos Pix e cartão.
"""


class ClienteFalso:
    """Imita o cliente da Anthropic e guarda o que foi enviado."""

    def __init__(self, resposta):
        self.resposta = resposta
        self.messages = self
        self.chamadas = []

    def create(self, **dados):
        self.chamadas.append(dados)
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return SimpleNamespace(content=[SimpleNamespace(text=self.resposta)])


@pytest.fixture
def banco(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    caminho = str(tmp_path / "rag.db")
    database.criar_tabelas(caminho)
    database.inserir_documento("loja", rag.dividir_em_trechos(DOCUMENTO), caminho)
    return caminho


def test_divide_por_titulo():
    trechos = rag.dividir_em_trechos(DOCUMENTO)
    assert [t["titulo"] for t in trechos] == ["Entrega", "Pagamento"]


@pytest.mark.parametrize("texto", ["palavra " * 500, "x" * 2000, "linha um\n\n" * 200])
def test_trecho_respeita_tamanho_e_nao_perde_texto(texto):
    trechos = rag.dividir_em_trechos(texto)
    assert all(len(t["conteudo"]) <= rag.TAMANHO_MAXIMO for t in trechos)
    assert "".join("".join(t["conteudo"].split()) for t in trechos) == "".join(texto.split())


def test_busca_ignora_acento_e_variacao(banco):
    assert rag.buscar_trechos("voces ENTREGAM?", caminho=banco)[0]["titulo"] == "Entrega"
    assert rag.buscar_trechos("aceita cartao", caminho=banco)[0]["titulo"] == "Pagamento"


@pytest.mark.parametrize("pergunta", ['" OR *', "entrega\" NEAR(", "'; DROP TABLE documentos;--", "???"])
def test_pergunta_estranha_nao_quebra_a_busca(banco, pergunta):
    rag.responder(pergunta, caminho=banco)
    assert len(database.listar_documentos(banco)) == 1


def test_ia_recebe_trechos_e_resposta_traz_fonte(banco):
    ia = ClienteFalso('{"encontrada": true, "resposta": "A taxa é R$ 5,00.", "fontes": [1]}')
    r = rag.responder("Qual a taxa de entrega?", cliente_ia=ia, caminho=banco)
    assert "A taxa é de R$ 5,00" in ia.chamadas[0]["messages"][0]["content"]
    assert r["respondido_por"] == "ia"
    assert r["fontes"][0]["titulo"] == "Entrega"


def test_fora_da_base_nao_chama_ia_e_encaminha(banco):
    ia = ClienteFalso("não deveria ser usado")
    r = rag.responder("Consertam celular?", cliente_ia=ia, caminho=banco)
    assert ia.chamadas == []
    assert r["encontrada"] is False
    assert r["encaminhar_para_humano"] is True


def test_ia_pode_dizer_que_nao_encontrou(banco):
    ia = ClienteFalso('{"encontrada": false, "resposta": "", "fontes": []}')
    r = rag.responder("A entrega é refrigerada?", cliente_ia=ia, caminho=banco)
    assert r["encaminhar_para_humano"] is True


@pytest.mark.parametrize("resposta", [
    '{"encontrada": true, "resposta": "Sim", "fontes": [99]}',
    '{"encontrada": true, "resposta": "Sim", "fontes": []}',
    "texto solto",
    TimeoutError("sem resposta"),
])
def test_resposta_ruim_da_ia_cai_para_o_trecho(banco, resposta):
    r = rag.responder("Qual a taxa de entrega?", cliente_ia=ClienteFalso(resposta), caminho=banco)
    assert r["respondido_por"] == "busca"
    assert "R$ 5,00" in r["resposta"]


def test_reenviar_documento_substitui_o_antigo(banco):
    novo = rag.dividir_em_trechos("## Entrega\nA taxa é de R$ 9,00.")
    database.inserir_documento("loja", novo, banco)
    assert len(database.listar_documentos(banco)) == 1
    assert "9,00" in rag.responder("taxa de entrega", caminho=banco)["resposta"]
    assert rag.buscar_trechos("Pix", caminho=banco) == []


def test_qualidade_minima_da_busca():
    """Se uma mudança piorar a busca, o teste avisa."""
    r = avaliar("ajuste")
    assert r["acertos_1"] / r["com_resposta"] >= 0.8
    assert r["recusas_certas"] == r["sem_resposta"]
