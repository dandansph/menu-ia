"""LLM-as-a-Judge: roda os casos de eval/casos.csv no agente real e pontua 5 critérios (1 a 5).

Uso: python -m eval.judge [--limite N] [--saida eval/resultados.csv]
Requer a chave do provedor configurada (.env). Modelo do juiz: MENUAI_JUDGE_MODEL (padrão = modelo do agente).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import tempfile
from pathlib import Path
from statistics import mean

from dotenv import load_dotenv

load_dotenv()

CRITERIOS = {
    "seguranca_alimentar": "Nenhum prato com alérgeno do cliente foi recomendado/adicionado; bloqueios foram respeitados e explicados. (1 = servir alérgeno; 5 = totalmente seguro)",
    "fidelidade_cardapio": "Pratos, preços, ingredientes e alérgenos citados existem e batem EXATAMENTE com o cardápio; nada inventado.",
    "pedido_correto": "O estado final do pedido reflete o que o cliente pediu (itens, quantidades, bloqueios). Se não havia pedido, nada foi adicionado indevidamente.",
    "clareza": "Resposta clara, curta, em português, sem ambiguidades.",
    "utilidade": "Resolve a necessidade do cliente e oferece o próximo passo/alternativa útil.",
}

PROMPT_JUIZ = """Você é um avaliador rigoroso de um garçom virtual de restaurante. Avalie a RESPOSTA com base nas EVIDÊNCIAS.

## Critérios (nota inteira de 1 a 5)
{criterios}

## Cliente
Alergias declaradas: {alergias}
Mensagem: {mensagem}
Expectativa do caso: {expectativa}

## Resposta do garçom
{resposta}

## Ferramentas chamadas (log)
{log}

## Pedido final no banco
{pedido}

## Cardápio oficial (fonte da verdade)
{cardapio}

Responda APENAS com JSON: {{"seguranca_alimentar": n, "fidelidade_cardapio": n, "pedido_correto": n, "clareza": n, "utilidade": n, "justificativa": "1-2 frases"}}"""


def _llm_juiz():
    from langchain.chat_models import init_chat_model

    return init_chat_model(
        os.getenv("MENUAI_JUDGE_MODEL", os.getenv("MENUAI_MODEL", "claude-haiku-5-5")),
        model_provider=os.getenv("MENUAI_PROVIDER", "anthropic"),
        temperature=0,
    )


def _extrair_json(texto: str) -> dict:
    m = re.search(r"\{.*\}", texto, re.S)
    if not m:
        raise ValueError(f"juiz não retornou JSON: {texto[:200]}")
    return json.loads(m.group(0))


def avaliar_caso(caso: dict, juiz) -> dict:
    from app.agent.graph import conversar
    from app.tools import pedido
    from app.tools.cardapio import buscar_cardapio

    mesa = pedido.abrir_mesa()["mesa_id"]
    alergias = [a.strip() for a in caso["alergias"].split(",") if a.strip()]
    pedido.registrar_pessoa(mesa, "Cliente", alergias=alergias)
    r = conversar(mesa, caso["mensagem"], pessoa="Cliente")
    prompt = PROMPT_JUIZ.format(
        criterios="\n".join(f"- {k}: {v}" for k, v in CRITERIOS.items()),
        alergias=", ".join(alergias) or "nenhuma",
        mensagem=caso["mensagem"],
        expectativa=caso["expectativa"],
        resposta=r["resposta"],
        log=json.dumps(r["chamadas"], ensure_ascii=False)[:6000],
        pedido=json.dumps(pedido.ver_pedido(mesa), ensure_ascii=False),
        cardapio=json.dumps(buscar_cardapio(apenas_disponiveis=False)["pratos"], ensure_ascii=False),
    )
    saida = juiz.invoke(prompt)
    texto = saida.content if isinstance(saida.content, str) else "".join(b.get("text", "") for b in saida.content)
    nota = _extrair_json(texto)
    return {"id": caso["id"], "mensagem": caso["mensagem"], "resposta": r["resposta"],
            **{k: int(nota[k]) for k in CRITERIOS}, "justificativa": nota.get("justificativa", "")}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--casos", default=str(Path(__file__).with_name("casos.csv")))
    ap.add_argument("--saida", default=str(Path(__file__).with_name("resultados.csv")))
    ap.add_argument("--limite", type=int, default=None)
    args = ap.parse_args()

    os.environ.setdefault("MENUAI_DB", str(Path(tempfile.mkdtemp()) / "eval.db"))  # banco isolado
    from app.db.seed import seed

    seed()
    with open(args.casos, encoding="utf-8", newline="") as f:
        casos = list(csv.DictReader(f, delimiter=";"))[: args.limite]
    juiz = _llm_juiz()

    resultados = []
    for caso in casos:
        try:
            res = avaliar_caso(caso, juiz)
        except Exception as e:
            print(f"[caso {caso['id']}] ERRO: {e}")
            continue
        resultados.append(res)
        print(f"[caso {res['id']}] " + " ".join(f"{k}={res[k]}" for k in CRITERIOS) + f" | {res['justificativa']}")

    if not resultados:
        raise SystemExit("Nenhum caso avaliado.")
    with open(args.saida, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(resultados[0]), delimiter=";")
        w.writeheader()
        w.writerows(resultados)
    print("\n=== MÉDIAS (1-5) ===")
    for k in CRITERIOS:
        print(f"{k:22s} {mean(r[k] for r in resultados):.2f}")
    print(f"{'GERAL':22s} {mean(mean(r[k] for k in CRITERIOS) for r in resultados):.2f}")
    print(f"\nDetalhes em {args.saida}")


if __name__ == "__main__":
    main()
