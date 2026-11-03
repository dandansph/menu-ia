"""Modelagem SQLite do MenuAI. Valores monetários são sempre INTEIROS em centavos."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

RAIZ = Path(__file__).resolve().parents[2]

SCHEMA = """
CREATE TABLE IF NOT EXISTS pratos (
    id              TEXT PRIMARY KEY,
    nome            TEXT NOT NULL,
    categoria       TEXT NOT NULL,
    preco_centavos  INTEGER NOT NULL CHECK (preco_centavos >= 0),
    ingredientes    TEXT NOT NULL DEFAULT '[]',   -- JSON
    alergenos       TEXT NOT NULL DEFAULT '[]',   -- JSON
    tags            TEXT NOT NULL DEFAULT '[]',   -- JSON
    disponivel      INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS mesas (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    status     TEXT NOT NULL DEFAULT 'aberta' CHECK (status IN ('aberta', 'fechada')),
    criada_em  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS pessoas (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,   -- ordem de entrada na mesa
    mesa_id       INTEGER NOT NULL REFERENCES mesas(id),
    nome          TEXT NOT NULL,
    alergias      TEXT NOT NULL DEFAULT '[]',          -- JSON
    restricoes    TEXT NOT NULL DEFAULT '[]',          -- JSON (restrições leves)
    preferencias  TEXT NOT NULL DEFAULT '[]'           -- JSON
);
CREATE TABLE IF NOT EXISTS pedidos (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    mesa_id  INTEGER NOT NULL REFERENCES mesas(id),
    status   TEXT NOT NULL DEFAULT 'rascunho' CHECK (status IN ('rascunho', 'confirmado'))
);
CREATE TABLE IF NOT EXISTS itens_pedido (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    pedido_id      INTEGER NOT NULL REFERENCES pedidos(id),
    prato_id       TEXT NOT NULL REFERENCES pratos(id),
    quantidade     INTEGER NOT NULL CHECK (quantidade > 0),
    compartilhado  INTEGER NOT NULL DEFAULT 0,
    consumidores   TEXT NOT NULL                       -- JSON: ids de pessoas
);
"""


def caminho_db() -> Path:
    return Path(os.getenv("MENUAI_DB", RAIZ / "data" / "menuai.db"))


@contextmanager
def conexao() -> Iterator[sqlite3.Connection]:
    """Abre uma conexão (com schema garantido), faz commit ao sair e fecha."""
    caminho = caminho_db()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(caminho)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.executescript(SCHEMA)
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()
