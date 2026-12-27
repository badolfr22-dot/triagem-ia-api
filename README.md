# Triagem IA API

![testes](https://github.com/badolfr22-dot/triagem-ia-api/actions/workflows/testes.yml/badge.svg)

API em **Python (FastAPI)** que recebe mensagens de clientes, usa **IA (Claude)** para classificar cada uma e guarda tudo num banco **SQL**. Também responde dúvidas com base nos documentos do próprio negócio (**RAG**), citando a fonte. O objetivo é que um pequeno negócio saiba na hora o que é urgente, sem precisar ler mensagem por mensagem.

## O problema

Barbearias, clínicas e escritórios recebem pedidos pelo WhatsApp, site, e-mail e Instagram. Tudo chega misturado: quem quer agendar, quem pede preço, quem está reclamando de uma cobrança. As reclamações graves acabam esperando junto com o "bom dia".

## A solução

```
Mensagem do cliente ──▶ POST /mensagens ──▶ Classificador ──▶ Banco SQLite
                                              │
                                ┌─────────────┴─────────────┐
                                │ IA (Claude)               │  se houver chave de API
                                │ regras por palavra-chave  │  plano B: se não houver chave ou a IA falhar
                                └───────────────────────────┘
```

Para cada mensagem a API devolve:

| Campo | Valores |
|---|---|
| `categoria` | agendamento, orcamento, reclamacao, duvida, outro |
| `urgencia` | baixa, media, alta |
| `resumo` | uma frase curta gerada pela IA |
| `status` | aberta, em_andamento, resolvida |

## Endpoints

| Método | Rota | O que faz |
|---|---|---|
| `POST` | `/mensagens` | Recebe e classifica uma mensagem |
| `GET` | `/mensagens?categoria=&urgencia=&status=` | Lista com filtros |
| `GET` | `/mensagens/{id}` | Detalhe de uma mensagem |
| `PATCH` | `/mensagens/{id}/status` | Atualiza o andamento do atendimento |
| `GET` | `/relatorio` | Totais por categoria e urgentes em aberto |
| `POST` | `/documentos` | Envia um documento (texto ou Markdown) para a base; o mesmo nome substitui o antigo |
| `GET` | `/documentos` | Lista os documentos |
| `DELETE` | `/documentos/{id}` | Remove um documento |
| `POST` | `/perguntas` | Responde com base nos documentos |
| `GET` | `/saude` | Verificação de funcionamento |

A documentação interativa (Swagger) fica em `/docs` quando a API está rodando.

### Exemplo

```bash
curl -X POST http://localhost:8000/mensagens \
  -H "Content-Type: application/json" \
  -d '{"cliente": "Bruno", "canal": "whatsapp", "texto": "Fui cobrado errado, quero reembolso"}'
```

```json
{
  "id": 1,
  "cliente": "Bruno",
  "canal": "whatsapp",
  "categoria": "reclamacao",
  "urgencia": "alta",
  "resumo": "Cliente relata cobrança indevida e pede reembolso.",
  "classificado_por": "ia",
  "status": "aberta",
  "criado_em": "2026-11-03T14:00:00+00:00"
}
```

## Respostas com base em documentos (RAG)

```
Documento ──▶ trechos por seção ──▶ SQLite FTS5
                                        │
Pergunta ──▶ busca os 3 melhores trechos ──▶ Claude responde só com eles ──▶ resposta + fontes
                    │
                    └── nada relevante: não chama a IA e encaminha para uma pessoa
```

```bash
curl -X POST http://localhost:8000/perguntas \
  -H "Content-Type: application/json" \
  -d '{"pergunta": "Quanto é a taxa de entrega?"}'
```

A resposta traz `fontes` (os trechos usados), `respondido_por` (`ia` ou `busca`) e `encaminhar_para_humano`. Sem chave de API, devolve o melhor trecho do documento como está. Há um documento fictício de exemplo em `exemplos/loja_exemplo.md`.

### Avaliação da busca

```bash
python -m avaliacao.avaliar
```

| Conjunto | Certo em 1º lugar | Certo entre os 3 primeiros | Recusou o que não está na base |
|---|---|---|---|
| Ajuste (usado para melhorar a busca) | 14/15 | 15/15 | 4/4 |
| Teste (não usado no ajuste) | 9/13 | 10/13 | 3/3 |

A amostra é pequena e mede só a busca, não o texto escrito pela IA. Os erros do conjunto de teste são quase todos de vocabulário: "levam em casa" não encontra "entrega". A busca é por palavras, com uma lista curta de sinônimos.

## Como rodar

```bash
git clone https://github.com/badolfr22-dot/triagem-ia-api.git
cd triagem-ia-api
python -m venv .venv && source .venv/bin/activate   # no Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env    # opcional: coloque sua ANTHROPIC_API_KEY
uvicorn app.main:app --reload
```

Depois é só abrir http://localhost:8000/docs.

Com Docker:

```bash
docker build -t triagem-ia-api .
docker run -p 8000:8000 -e ANTHROPIC_API_KEY=sua_chave triagem-ia-api
```

## Testes

```bash
pytest -v
```

Os testes não chamam a IA de verdade. Um cliente falso simula as respostas, inclusive respostas fora do padrão e erros de conexão, para garantir que o plano B entra em ação. Os testes rodam automaticamente no GitHub Actions a cada envio de código.

## Decisões técnicas

- **Plano B sem IA:** se a chave não existir, a IA demorar ou responder algo fora do formato, a API classifica por regras e marca `classificado_por: "regras"`. O atendimento não para.
- **Validação da resposta da IA:** a resposta só é aceita se a categoria e a urgência estiverem na lista permitida. Isso evita que um texto inesperado da IA quebre o sistema.
- **SQL puro com parâmetros (`?`):** as consultas ficam visíveis e protegidas contra SQL injection, o que é coberto por teste. Para trocar por PostgreSQL basta mudar o arquivo `app/database.py`.
- **Busca por palavras (BM25) antes de embeddings:** o FTS5 já vem no SQLite, não custa nada por consulta e não exige outro serviço. A avaliação mostra onde ele falha e serve de comparação para uma futura busca por embeddings.
- **A IA precisa citar a fonte:** resposta sem fonte, ou com uma fonte que não existe, é descartada e entra o plano B.
- **Índices** em `categoria` e `status`, os campos mais usados nos filtros.

## Estrutura

```
app/
  main.py           # rotas da API e validação de entrada (Pydantic)
  classificador.py  # IA + regras de plano B
  rag.py            # divide documentos, busca trechos e responde com fonte
  database.py       # SQL e acesso ao SQLite
avaliacao/          # perguntas de teste e medição da busca
exemplos/           # documento fictício para experimentar
tests/              # pytest: classificador, RAG, banco e API
```

## Próximos passos

- Busca por embeddings, comparada com a atual na mesma avaliação
- Integrar com o **n8n** para receber mensagens do WhatsApp e do formulário do site automaticamente
- Painel simples para a equipe acompanhar os atendimentos
- Autenticação por chave de API (necessária antes de publicar: hoje qualquer um que acesse a API pode alterar os documentos)

---

Feito por **Matheus Paulino** · [Portfólio](https://badolfr22-dot.github.io) · [LinkedIn](https://www.linkedin.com/in/matheus-paulino-a9a313444)
