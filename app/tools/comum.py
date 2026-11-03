"""Utilitários compartilhados pelas ferramentas determinísticas."""
from __future__ import annotations

import unicodedata
from functools import wraps
from typing import Any, Callable


class ErroNegocio(Exception):
    """Violação de regra de negócio (mesa fechada, prato inexistente, etc.)."""

    def __init__(self, mensagem: str, codigo: int = 400):
        super().__init__(mensagem)
        self.codigo = codigo


def seguro(f: Callable[..., dict]) -> Callable[..., dict]:
    """Converte ErroNegocio em {'ok': False, 'erro': ..., 'codigo': ...} para o agente enxergar o erro."""

    @wraps(f)
    def interno(*args: Any, **kwargs: Any) -> dict:
        try:
            return f(*args, **kwargs)
        except ErroNegocio as e:
            return {"ok": False, "erro": str(e), "codigo": e.codigo}

    return interno


def normalizar(texto: str) -> str:
    """minúsculas, sem acentos, sem espaços nas pontas."""
    sem_acento = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode("ascii")
    return sem_acento.lower().strip()


def brl(centavos: int) -> str:
    """6890 -> 'R$ 68,90'."""
    sinal = "-" if centavos < 0 else ""
    c = abs(int(centavos))
    return f"{sinal}R$ {c // 100:,}".replace(",", ".") + f",{c % 100:02d}"


def lista_limpa(valores: list[str] | None) -> list[str]:
    """Remove vazios/duplicados preservando a ordem."""
    vistos: dict[str, str] = {}
    for v in valores or []:
        v = str(v).strip()
        if v and normalizar(v) not in vistos:
            vistos[normalizar(v)] = v
    return list(vistos.values())
