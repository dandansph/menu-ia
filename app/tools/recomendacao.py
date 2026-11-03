"""Recomendação: filtro de alérgenos + ranking 100% em código. O LLM só escolhe entre os candidatos."""
from __future__ import annotations

from app.db.models import conexao
from app.tools.alergenos import pessoas_em_conflito
from app.tools.cardapio import listar_pratos, obter_prato
from app.tools.comum import normalizar, seguro
from app.tools.pedido import _mesa, pessoas_da_mesa

LIMITE_CANDIDATOS = 10
LIMITE_ESCOLHAS = 3
PONTOS_PREFERENCIA = 2
PONTOS_RESTRICAO = -1

# Últimos candidatos oferecidos ao LLM por mesa (para validar as escolhas dele).
_ULTIMOS_CANDIDATOS: dict[int, list[str]] = {}


def _atributos(p: dict) -> set[str]:
    return {normalizar(t) for t in p["tags"]} | {normalizar(p["categoria"])} | {normalizar(i) for i in p["ingredientes"]}


def pontuar(prato: dict, pessoas: list[dict]) -> tuple[int, list[str]]:
    """+2 por preferência atendida, -1 por restrição leve atingida (por pessoa)."""
    attrs = _atributos(prato)
    pontos, motivos = 0, []
    for p in pessoas:
        for pref in p["preferencias"]:
            if normalizar(pref) in attrs:
                pontos += PONTOS_PREFERENCIA
                motivos.append(f"+{PONTOS_PREFERENCIA} {p['nome']} gosta de {pref}")
        for rest in p["restricoes"]:
            if normalizar(rest) in attrs:
                pontos += PONTOS_RESTRICAO
                motivos.append(f"{PONTOS_RESTRICAO} {p['nome']} evita {rest}")
    if "mais-vendido" in prato["tags"]:
        motivos.append("mais vendido")
    return pontos, motivos


@seguro
def recomendar_pratos(mesa_id: int, pessoas: list[str] | None = None, categoria: str | None = None) -> dict:
    """Retorna até 10 candidatos SEGUROS, já ranqueados, para o LLM escolher até 3.

    1) remove pratos indisponíveis; 2) remove pratos com alérgenos de QUALQUER pessoa considerada;
    3) pontua (+2 preferência, -1 restrição leve); 4) devolve o top 10.

    Args:
        mesa_id: id da mesa.
        pessoas: nomes a considerar (padrão: todas da mesa).
        categoria: restringe a 'entrada', 'principal', 'sobremesa' ou 'bebida'.
    """
    with conexao() as c:
        _mesa(c, mesa_id)
        todas = pessoas_da_mesa(c, mesa_id)
        alvo = [p for p in todas if not pessoas or normalizar(p["nome"]) in {normalizar(n) for n in pessoas}]
        pratos = listar_pratos(c)
    ranking = []
    for prato in pratos:
        if not prato["disponivel"]:
            continue
        if categoria and normalizar(prato["categoria"]) != normalizar(categoria):
            continue
        if pessoas_em_conflito(prato, alvo):
            continue
        pontos, motivos = pontuar(prato, alvo)
        ranking.append((pontos, "mais-vendido" in prato["tags"], prato, motivos))
    ranking.sort(key=lambda t: (-t[0], not t[1], t[2]["id"]))
    top = ranking[:LIMITE_CANDIDATOS]
    _ULTIMOS_CANDIDATOS[mesa_id] = [t[2]["id"] for t in top]
    return {
        "ok": True,
        "instrucao": f"Escolha NO MÁXIMO {LIMITE_ESCOLHAS} destes ids e chame apresentar_recomendacoes.",
        "candidatos": [{**t[2], "pontuacao": t[0], "motivos": t[3]} for t in top],
    }


@seguro
def validar_recomendacao(mesa_id: int, escolhas: list[dict]) -> dict:
    """Valida as escolhas do LLM: ids precisam estar entre os candidatos oferecidos (e continuar seguros).

    Args:
        escolhas: lista de {'prato_id': str, 'justificativa': str}.
    Returns: apenas as escolhas válidas (máx. 3) + as rejeitadas com o motivo.
    """
    permitidos = set(_ULTIMOS_CANDIDATOS.get(mesa_id, []))
    validas, rejeitadas = [], []
    with conexao() as c:
        _mesa(c, mesa_id)
        pessoas = pessoas_da_mesa(c, mesa_id)
        for e in escolhas:
            pid = str(e.get("prato_id", "")).strip().lower()
            if pid not in permitidos:
                rejeitadas.append({"prato_id": pid, "motivo": "fora da lista de candidatos"})
                continue
            prato = obter_prato(c, pid)
            if not prato["disponivel"] or pessoas_em_conflito(prato, pessoas):
                rejeitadas.append({"prato_id": pid, "motivo": "indisponível ou incompatível com alergias"})
                continue
            if any(v["id"] == pid for v in validas):
                continue
            if len(validas) >= LIMITE_ESCOLHAS:
                rejeitadas.append({"prato_id": pid, "motivo": f"máximo de {LIMITE_ESCOLHAS} recomendações"})
                continue
            validas.append({**prato, "justificativa": str(e.get("justificativa", "")).strip()})
    return {"ok": True, "pratos": validas, "rejeitadas": rejeitadas}
