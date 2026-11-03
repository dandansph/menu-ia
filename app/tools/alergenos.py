"""Filtro DETERMINÍSTICO de alérgenos. Nenhuma decisão de segurança alimentar passa pelo LLM."""
from __future__ import annotations

import re

from app.tools.comum import normalizar

ALERGENOS_BASE = ["gluten", "lactose", "leite", "ovo", "amendoim", "castanhas", "soja", "peixe", "crustaceos", "gergelim"]

# Grupos de termos equivalentes (já normalizados: sem acento e minúsculos).
_GRUPOS: list[set[str]] = [
    {"lactose", "leite", "laticinio", "laticinios", "queijo", "mussarela"},
    {"gluten", "trigo", "centeio", "cevada", "celiaca", "celiaco"},
    {"ovo", "ovos"},
    {"amendoim", "amendoins"},
    {"castanhas", "castanha", "nozes", "noz", "amendoa", "amendoas", "avela", "pistache", "castanha de caju", "castanha do para"},
    {"soja", "shoyu", "tofu"},
    {"peixe", "peixes", "salmao", "atum", "anchova", "bacalhau", "tilapia"},
    {"crustaceos", "crustaceo", "camarao", "camaroes", "lagosta", "siri", "caranguejo", "marisco", "mariscos"},
    {"gergelim", "tahine"},
]


def _tem_termo(termo: str, texto: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(termo)}(?![a-z])", texto) is not None


def expandir(alergia: str) -> set[str]:
    """Expande um termo livre ('camarão', 'alergia a leite') para todos os sinônimos conhecidos."""
    n = normalizar(alergia)
    termos = {n}
    for grupo in _GRUPOS:
        if any(_tem_termo(t, n) for t in grupo):
            termos |= grupo
    if "frutos do mar" in n:
        termos |= {"crustaceos", "camarao", "lagosta", "siri", "caranguejo", "peixe", "peixes", "salmao", "atum"}
    return termos


def conflitos(prato: dict, alergias: list[str]) -> list[str]:
    """Retorna as alergias (como declaradas) que conflitam com o prato. Lista vazia = seguro.

    Duas camadas: (1) alérgenos declarados no prato via grupos de sinônimos;
    (2) busca dos sinônimos no texto dos ingredientes (rede de segurança)."""
    declarados: set[str] = set()
    for a in prato.get("alergenos", []):
        declarados |= expandir(a)
    texto_ingredientes = " | ".join(normalizar(i) for i in prato.get("ingredientes", []))
    achados = []
    for alergia in alergias:
        termos = expandir(alergia)
        if termos & declarados or any(len(t) >= 3 and _tem_termo(t, texto_ingredientes) for t in termos):
            achados.append(alergia)
    return achados


def pessoas_em_conflito(prato: dict, pessoas: list[dict]) -> list[dict]:
    """Para cada pessoa afetada: {'pessoa': nome, 'alergias': [...]}."""
    saida = []
    for p in pessoas:
        c = conflitos(prato, p.get("alergias", []))
        if c:
            saida.append({"pessoa": p["nome"], "alergias": c})
    return saida
