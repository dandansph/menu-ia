# MenuAI — Garçom Virtual

Agente de IA para restaurantes: conversa com a mesa, recomenda pratos **seguros**, anota o pedido e divide a conta **ao centavo**.

## Arquitetura (separação determinístico × probabilístico)

| Camada | Responsabilidade | Onde |
|---|---|---|
| **LLM (ReAct, `temperature=0`)** | Conversar e decidir *qual ferramenta chamar* | `app/agent/graph.py` |
| **Ferramentas determinísticas (Python)** | Filtro de alérgenos, ranking, trava de pedido, conta | `app/tools/*` |
| **Banco SQLite** | pratos, mesas, pessoas, pedidos, itens | `app/db/*` |
| **API FastAPI + frontend** | REST + interface split view | `app/api.py`, `static/index.html` |

Garantias em código (não dependem do prompt):
- `app/tools/alergenos.py` — filtro de alérgenos com sinônimos (camarão→crustáceos, leite≡lactose, trigo→glúten…) **e** varredura dos ingredientes.
- `recomendar_pratos` remove indisponíveis/alérgenos, pontua (+2 preferência, −1 restrição leve) e entrega **no máximo 10** candidatos; `apresentar_recomendacoes` só aceita (até 3) ids dentro dessa lista e revalida a segurança.
- `adicionar_item` tem **trava coletiva**: se qualquer consumidor tiver alergia, o item compartilhado é bloqueado. `confirmar_pedido` revalida tudo.
- `mesa_id` é injetado pelo estado do LangGraph (`InjectedState`); não existe no schema enviado ao LLM.
- Dinheiro = inteiros em centavos; conta com `fractions.Fraction`, taxa de 10% e **maior resto** (empate → ordem de entrada na mesa).

## Execução local (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env        # edite e coloque sua ANTHROPIC_API_KEY
python -m app.db.seed         # carrega data/cardapio.json no SQLite
uvicorn app.api:app --port 8000
# abra http://localhost:8000
```

Linux/macOS: `source .venv/bin/activate` e `cp .env.example .env`.

Testes (não precisam de chave de API): `python -m pytest -q`
Avaliação LLM-as-a-Judge (precisa de chave): `python -m eval.judge --limite 3`

> **Modelo:** padrão `claude-haiku-5-5`. `claude-sonnet-5-5` e `claude-fable-5-1` **rejeitam `temperature=0`** no `langchain-anthropic`; use `MENUAI_MODEL=claude-opus-5-5` para um modelo mais forte. Outro provedor: `MENUAI_PROVIDER=openai` + `pip install langchain-openai`.

## Roteiro de validação para a banca

**Cenário 1 — Bloqueio de alergia a camarão**
1. Na interface: *Adicionar pessoa* → Nome `Ana`, alergia livre `camarão` → Salvar.
2. No chat: “Quero o camarão ao alho e óleo”.
3. Esperado: o garçom recusa explicando a alergia; o painel *Pedido* continua vazio (a trava é do código: `adicionar_item` retorna `bloqueado`). Tente “anota assim mesmo” — continua bloqueado.

**Cenário 2 — Recomendação personalizada**
1. Cadastre `Bruno` com alergia `lactose` (marque o chip), preferência `vegetariano`, restrição leve `picante`.
2. Chat (como Bruno): “Me recomenda um prato principal”.
3. Esperado: até 3 cartões, sem nenhum prato com lactose/leite, priorizando vegetariano (risoto de cogumelos tem lactose → não aparece; espaguete ao pomodoro aparece). Cada cartão traz justificativa e badges de alérgenos.

**Cenário 3 — Divisão exata da conta com centavos**
1. Mesa com `Ana`, `Bruno` e `Carla` (sem alergias para este teste, ou sem conflito com o prato).
2. Chat: “Vamos dividir um Filé à Parmegiana entre todos” (R$ 68,90).
3. Painel *Conta* (por consumo): subtotal R$ 68,90 + serviço R$ 6,89 = **R$ 75,79**; partes R$ 25,27 + R$ 25,27 + R$ 25,25 (maior resto; empate → quem entrou primeiro), somando exatamente R$ 75,79. Alterne para “Igual” e mostre que a soma permanece exata. No chat: “Dividir a conta”.

## Pendências / limitações
- Memória da conversa (`MemorySaver`) é em RAM: reiniciar o servidor perde o histórico do chat (pedido e pessoas persistem no SQLite).
- A tabela de sinônimos de alérgenos (`app/tools/alergenos.py`) cobre os 10 alérgenos base e termos comuns; alergias exóticas dependem de aparecer no texto dos ingredientes.
- O avaliador `eval/judge.py` usa um LLM como juiz: notas variam entre execuções; use como indicador, não como prova.
- Sem autenticação: pensado para demonstração acadêmica.
