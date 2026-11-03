"""Carga inicial do cardápio. Uso: python -m app.db.seed"""
from __future__ import annotations

import json

from app.db.models import RAIZ, caminho_db, conexao

CARDAPIO_JSON = RAIZ / "data" / "cardapio.json"


def seed() -> int:
    """Insere/atualiza os pratos de data/cardapio.json. Retorna quantos pratos foram carregados."""
    dados = json.loads(CARDAPIO_JSON.read_text(encoding="utf-8"))
    with conexao() as c:
        for p in dados["pratos"]:
            c.execute(
                "INSERT OR REPLACE INTO pratos (id, nome, categoria, preco_centavos, ingredientes, alergenos, tags, disponivel)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    p["id"], p["nome"], p["categoria"], int(p["preco_centavos"]),
                    json.dumps(p["ingredientes"], ensure_ascii=False),
                    json.dumps(p["alergenos"], ensure_ascii=False),
                    json.dumps(p["tags"], ensure_ascii=False),
                    int(p["disponivel"]),
                ),
            )
    return len(dados["pratos"])


def seed_se_vazio() -> None:
    with conexao() as c:
        vazio = c.execute("SELECT COUNT(*) FROM pratos").fetchone()[0] == 0
    if vazio:
        seed()


if __name__ == "__main__":
    print(f"{seed()} pratos carregados em {caminho_db()}")
