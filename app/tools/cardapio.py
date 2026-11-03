"""Consulta ao cardápio (somente leitura)."""
from __future__ import annotations

import json
import sqlite3

from app.db.models import conexao
from app.tools.alergenos import conflitos
from app.tools.comum import ErroNegocio, brl, normalizar, seguro


def linha_para_prato(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"],
        "nome": r["nome"],
        "categoria": r["categoria"],
        "preco_centavos": r["preco_centavos"],
        "preco_formatado": brl(r["preco_centavos"]),
        "ingredientes": json.loads(r["ingredientes"]),
        "alergenos": json.loads(r["alergenos"]),
        "tags": json.loads(r["tags"]),
        "disponivel": bool(r["disponivel"]),
    }


def obter_prato(c: sqlite3.Connection, prato_id: str) -> dict:
    """Busca por id (ex.: 'p05') ou, como fallback, por nome exato normalizado."""
    r = c.execute("SELECT * FROM pratos WHERE id = ?", (str(prato_id).strip().lower(),)).fetchone()
    if r is None:
        alvo = normalizar(prato_id)
        for cand in c.execute("SELECT * FROM pratos"):
            if normalizar(cand["nome"]) == alvo:
                r = cand
                break
    if r is None:
        raise ErroNegocio(f"Prato '{prato_id}' não existe no cardápio.", 404)
    return linha_para_prato(r)


def listar_pratos(c: sqlite3.Connection) -> list[dict]:
    return [linha_para_prato(r) for r in c.execute("SELECT * FROM pratos ORDER BY id")]


@seguro
def buscar_cardapio(
    categoria: str | None = None,
    tag: str | None = None,
    sem_alergenos: list[str] | None = None,
    apenas_disponiveis: bool = True,
) -> dict:
    """Lista pratos do cardápio com filtros opcionais.

    Args:
        categoria: 'entrada', 'principal', 'sobremesa' ou 'bebida'.
        tag: filtra por tag (ex.: 'vegetariano', 'picante', 'mais-vendido').
        sem_alergenos: exclui pratos que contenham qualquer um destes alérgenos (filtro em código).
        apenas_disponiveis: se True, oculta pratos indisponíveis.
    """
    with conexao() as c:
        pratos = listar_pratos(c)
    saida = []
    for p in pratos:
        if apenas_disponiveis and not p["disponivel"]:
            continue
        if categoria and normalizar(p["categoria"]) != normalizar(categoria):
            continue
        if tag and normalizar(tag) not in {normalizar(t) for t in p["tags"]}:
            continue
        if sem_alergenos and conflitos(p, sem_alergenos):
            continue
        saida.append(p)
    return {"ok": True, "total": len(saida), "pratos": saida}


@seguro
def detalhar_prato(prato_id: str) -> dict:
    """Retorna todos os detalhes de um prato (ingredientes, alérgenos, tags, preço, disponibilidade)."""
    with conexao() as c:
        return {"ok": True, "prato": obter_prato(c, prato_id)}


__all__ = ["buscar_cardapio", "detalhar_prato", "obter_prato", "listar_pratos"]
