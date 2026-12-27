"""Mede a qualidade da busca com perguntas de resposta conhecida.

Uso (na raiz do projeto): python -m avaliacao.avaliar

As perguntas têm dois conjuntos: "ajuste" (usado para melhorar a busca) e "teste"
(não usado no ajuste, por isso é a nota mais honesta).

Avalia só a etapa de busca: não chama a IA, então roda de graça.
"""

import json
import tempfile
from pathlib import Path

from app import database
from app.rag import buscar_trechos, dividir_em_trechos

RAIZ = Path(__file__).resolve().parent.parent


def avaliar(conjunto: str) -> dict:
    perguntas = json.loads((RAIZ / "avaliacao/perguntas.json").read_text(encoding="utf-8"))
    perguntas = [p for p in perguntas if p["conjunto"] == conjunto]
    texto = (RAIZ / "exemplos/loja_exemplo.md").read_text(encoding="utf-8")

    acertos_1 = acertos_3 = recusas = 0
    erros = []
    with tempfile.TemporaryDirectory() as pasta:
        banco = str(Path(pasta) / "avaliacao.db")
        database.criar_tabelas(banco)
        database.inserir_documento("loja_exemplo", dividir_em_trechos(texto), banco)

        for item in perguntas:
            titulos = [t["titulo"] for t in buscar_trechos(item["pergunta"], limite=3, caminho=banco)]
            esperado = item["titulo_esperado"]
            if esperado is None:
                certo = not titulos
                recusas += certo
            else:
                certo = titulos[:1] == [esperado]
                acertos_1 += certo
                acertos_3 += esperado in titulos
            if not certo:
                erros.append({"pergunta": item["pergunta"], "esperado": esperado, "encontrado": titulos})

    fora = sum(p["titulo_esperado"] is None for p in perguntas)
    return {"com_resposta": len(perguntas) - fora, "acertos_1": acertos_1, "acertos_3": acertos_3,
            "sem_resposta": fora, "recusas_certas": recusas, "erros": erros}


if __name__ == "__main__":
    for nome in ("ajuste", "teste"):
        r = avaliar(nome)
        print(f"Conjunto de {nome}")
        print(f"  Trecho certo em 1º lugar:       {r['acertos_1']}/{r['com_resposta']}")
        print(f"  Trecho certo entre os 3 1ºs:    {r['acertos_3']}/{r['com_resposta']}")
        print(f"  Recusou o que não está na base: {r['recusas_certas']}/{r['sem_resposta']}")
        for erro in r["erros"]:
            print(f"    errou: {erro['pergunta']} | esperado: {erro['esperado']} | veio: {erro['encontrado']}")
