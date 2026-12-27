"""Acesso ao banco de dados SQLite.

Uso SQL puro (módulo sqlite3 da biblioteca padrão) para deixar as consultas
visíveis e fáceis de entender. Trocar para PostgreSQL depois exige mudar só
este arquivo.
"""

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

CAMINHO_PADRAO = os.getenv("DATABASE_PATH", "triagem.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS mensagens (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente     TEXT    NOT NULL,
    canal       TEXT    NOT NULL,
    texto       TEXT    NOT NULL,
    categoria   TEXT    NOT NULL,
    urgencia    TEXT    NOT NULL,
    resumo      TEXT    NOT NULL,
    classificado_por TEXT NOT NULL,
    status      TEXT    NOT NULL DEFAULT 'aberta',
    criado_em   TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mensagens_categoria ON mensagens (categoria);
CREATE INDEX IF NOT EXISTS idx_mensagens_status    ON mensagens (status);

CREATE TABLE IF NOT EXISTS documentos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    nome      TEXT NOT NULL UNIQUE,
    total_trechos INTEGER NOT NULL,
    criado_em TEXT NOT NULL
);
-- FTS5: busca por texto do próprio SQLite, que ignora acentos e ordena por relevância (BM25).
CREATE VIRTUAL TABLE IF NOT EXISTS trechos USING fts5(
    titulo, conteudo, documento_id UNINDEXED, tokenize = 'unicode61 remove_diacritics 2'
);
"""


@contextmanager
def conectar(caminho: str | None = None):
    conexao = sqlite3.connect(caminho or CAMINHO_PADRAO)
    conexao.row_factory = sqlite3.Row
    try:
        yield conexao
        conexao.commit()
    finally:
        conexao.close()


def criar_tabelas(caminho: str | None = None) -> None:
    with conectar(caminho) as conexao:
        conexao.executescript(SCHEMA)


def inserir_mensagem(dados: dict, caminho: str | None = None) -> dict:
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with conectar(caminho) as conexao:
        cursor = conexao.execute(
            """
            INSERT INTO mensagens
                (cliente, canal, texto, categoria, urgencia, resumo,
                 classificado_por, criado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                dados["cliente"],
                dados["canal"],
                dados["texto"],
                dados["categoria"],
                dados["urgencia"],
                dados["resumo"],
                dados["classificado_por"],
                agora,
            ),
        )
        novo_id = cursor.lastrowid
    return buscar_mensagem(novo_id, caminho)


def buscar_mensagem(mensagem_id: int, caminho: str | None = None) -> dict | None:
    with conectar(caminho) as conexao:
        linha = conexao.execute(
            "SELECT * FROM mensagens WHERE id = ?", (mensagem_id,)
        ).fetchone()
    return dict(linha) if linha else None


def listar_mensagens(
    categoria: str | None = None,
    urgencia: str | None = None,
    status: str | None = None,
    limite: int = 50,
    caminho: str | None = None,
) -> list[dict]:
    filtros, valores = [], []
    for coluna, valor in (("categoria", categoria), ("urgencia", urgencia), ("status", status)):
        if valor:
            filtros.append(f"{coluna} = ?")  # nome da coluna vem do código, não do usuário
            valores.append(valor)

    sql = "SELECT * FROM mensagens"
    if filtros:
        sql += " WHERE " + " AND ".join(filtros)
    sql += " ORDER BY id DESC LIMIT ?"
    valores.append(limite)

    with conectar(caminho) as conexao:
        linhas = conexao.execute(sql, valores).fetchall()
    return [dict(linha) for linha in linhas]


def atualizar_status(mensagem_id: int, status: str, caminho: str | None = None) -> dict | None:
    with conectar(caminho) as conexao:
        conexao.execute(
            "UPDATE mensagens SET status = ? WHERE id = ?", (status, mensagem_id)
        )
    return buscar_mensagem(mensagem_id, caminho)


def gerar_relatorio(caminho: str | None = None) -> dict:
    with conectar(caminho) as conexao:
        total = conexao.execute("SELECT COUNT(*) FROM mensagens").fetchone()[0]
        por_categoria = conexao.execute(
            "SELECT categoria, COUNT(*) AS qtd FROM mensagens GROUP BY categoria ORDER BY qtd DESC"
        ).fetchall()
        por_urgencia = conexao.execute(
            "SELECT urgencia, COUNT(*) AS qtd FROM mensagens GROUP BY urgencia"
        ).fetchall()
        abertas_alta = conexao.execute(
            "SELECT COUNT(*) FROM mensagens WHERE urgencia = 'alta' AND status = 'aberta'"
        ).fetchone()[0]
    return {
        "total": total,
        "por_categoria": {l["categoria"]: l["qtd"] for l in por_categoria},
        "por_urgencia": {l["urgencia"]: l["qtd"] for l in por_urgencia},
        "urgentes_em_aberto": abertas_alta,
    }


def inserir_documento(nome: str, trechos: list[dict], caminho: str | None = None) -> dict:
    """Guarda um documento já dividido em trechos. Se o nome já existir, substitui."""
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with conectar(caminho) as conexao:
        antigo = conexao.execute("SELECT id FROM documentos WHERE nome = ?", (nome,)).fetchone()
        if antigo:
            _apagar_documento(conexao, antigo["id"])
        documento_id = conexao.execute(
            "INSERT INTO documentos (nome, total_trechos, criado_em) VALUES (?, ?, ?)",
            (nome, len(trechos), agora),
        ).lastrowid
        conexao.executemany(
            "INSERT INTO trechos (titulo, conteudo, documento_id) VALUES (?, ?, ?)",
            [(t["titulo"], t["conteudo"], documento_id) for t in trechos],
        )
    return {"id": documento_id, "nome": nome, "total_trechos": len(trechos), "criado_em": agora}


def listar_documentos(caminho: str | None = None) -> list[dict]:
    with conectar(caminho) as conexao:
        linhas = conexao.execute("SELECT * FROM documentos ORDER BY nome").fetchall()
    return [dict(linha) for linha in linhas]


def remover_documento(documento_id: int, caminho: str | None = None) -> bool:
    with conectar(caminho) as conexao:
        return _apagar_documento(conexao, documento_id)


def _apagar_documento(conexao: sqlite3.Connection, documento_id: int) -> bool:
    conexao.execute("DELETE FROM trechos WHERE documento_id = ?", (documento_id,))
    return conexao.execute("DELETE FROM documentos WHERE id = ?", (documento_id,)).rowcount > 0


def buscar_texto(consulta: str, limite: int = 20, caminho: str | None = None) -> list[dict]:
    """Busca na sintaxe do FTS5. O título pesa o dobro do conteúdo."""
    with conectar(caminho) as conexao:
        linhas = conexao.execute(
            """
            SELECT trechos.titulo, trechos.conteudo, documentos.nome AS documento
            FROM trechos JOIN documentos ON documentos.id = trechos.documento_id
            WHERE trechos MATCH ?
            ORDER BY bm25(trechos, 2.0, 1.0)
            LIMIT ?
            """,
            (consulta, limite),
        ).fetchall()
    return [dict(linha) for linha in linhas]
