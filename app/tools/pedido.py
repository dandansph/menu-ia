"""Mesa, pessoas e pedido. Toda trava de segurança alimentar é executada aqui, em Python."""
from __future__ import annotations

import json
import sqlite3

from app.db.models import conexao
from app.tools.alergenos import pessoas_em_conflito
from app.tools.cardapio import obter_prato
from app.tools.comum import ErroNegocio, brl, lista_limpa, normalizar, seguro


# ---------- helpers internos ----------
def _mesa(c: sqlite3.Connection, mesa_id: int, aberta: bool = False) -> sqlite3.Row:
    m = c.execute("SELECT * FROM mesas WHERE id = ?", (mesa_id,)).fetchone()
    if m is None:
        raise ErroNegocio(f"Mesa {mesa_id} não encontrada.", 404)
    if aberta and m["status"] != "aberta":
        raise ErroNegocio(f"A mesa {mesa_id} está fechada.", 409)
    return m


def _pessoa(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"],
        "nome": r["nome"],
        "alergias": json.loads(r["alergias"]),
        "restricoes": json.loads(r["restricoes"]),
        "preferencias": json.loads(r["preferencias"]),
    }


def pessoas_da_mesa(c: sqlite3.Connection, mesa_id: int) -> list[dict]:
    """Pessoas na ordem de entrada (id crescente) — a ordem é usada como desempate na conta."""
    return [_pessoa(r) for r in c.execute("SELECT * FROM pessoas WHERE mesa_id = ? ORDER BY id", (mesa_id,))]


def _resolver_pessoas(c: sqlite3.Connection, mesa_id: int, nomes: list[str]) -> list[dict]:
    todas = pessoas_da_mesa(c, mesa_id)
    saida = []
    for nome in nomes:
        achada = next((p for p in todas if normalizar(p["nome"]) == normalizar(nome)), None)
        if achada is None:
            conhecidas = ", ".join(p["nome"] for p in todas) or "nenhuma"
            raise ErroNegocio(f"Pessoa '{nome}' não está cadastrada na mesa. Cadastradas: {conhecidas}.", 404)
        if achada not in saida:
            saida.append(achada)
    return saida


def _pedido_rascunho(c: sqlite3.Connection, mesa_id: int) -> int:
    r = c.execute("SELECT id FROM pedidos WHERE mesa_id = ? AND status = 'rascunho'", (mesa_id,)).fetchone()
    if r:
        return r["id"]
    return c.execute("INSERT INTO pedidos (mesa_id) VALUES (?)", (mesa_id,)).lastrowid


def itens_da_mesa(c: sqlite3.Connection, mesa_id: int) -> list[dict]:
    """Itens de todos os pedidos da mesa, com consumidores (ids) e preço total em centavos."""
    linhas = c.execute(
        "SELECT i.*, p.status AS status_pedido, pr.nome, pr.preco_centavos FROM itens_pedido i"
        " JOIN pedidos p ON p.id = i.pedido_id JOIN pratos pr ON pr.id = i.prato_id"
        " WHERE p.mesa_id = ? ORDER BY i.id",
        (mesa_id,),
    ).fetchall()
    return [
        {
            "item_id": r["id"],
            "pedido_id": r["pedido_id"],
            "status": r["status_pedido"],
            "prato_id": r["prato_id"],
            "nome": r["nome"],
            "quantidade": r["quantidade"],
            "preco_unitario_centavos": r["preco_centavos"],
            "valor_centavos": r["preco_centavos"] * r["quantidade"],
            "compartilhado": bool(r["compartilhado"]),
            "consumidores_ids": json.loads(r["consumidores"]),
        }
        for r in linhas
    ]


# ---------- mesa ----------
@seguro
def abrir_mesa() -> dict:
    """Abre uma nova mesa e retorna seu id."""
    with conexao() as c:
        mesa_id = c.execute("INSERT INTO mesas DEFAULT VALUES").lastrowid
    return {"ok": True, "mesa_id": mesa_id, "status": "aberta"}


@seguro
def fechar_mesa(mesa_id: int) -> dict:
    """Fecha a mesa (nenhum item novo é aceito depois)."""
    with conexao() as c:
        _mesa(c, mesa_id)
        c.execute("UPDATE mesas SET status = 'fechada' WHERE id = ?", (mesa_id,))
    return {"ok": True, "mesa_id": mesa_id, "status": "fechada"}


@seguro
def obter_mesa(mesa_id: int) -> dict:
    """Retorna status da mesa e as pessoas cadastradas."""
    with conexao() as c:
        m = _mesa(c, mesa_id)
        return {"ok": True, "mesa_id": m["id"], "status": m["status"], "pessoas": pessoas_da_mesa(c, mesa_id)}


# ---------- pessoas ----------
@seguro
def registrar_pessoa(
    mesa_id: int,
    nome: str,
    alergias: list[str] | None = None,
    restricoes: list[str] | None = None,
    preferencias: list[str] | None = None,
    mesclar: bool = False,
) -> dict:
    """Cadastra (ou atualiza) uma pessoa da mesa com alergias, restrições leves e preferências.

    Args:
        mesa_id: id da mesa.
        nome: nome da pessoa (único por mesa, sem diferenciar maiúsculas/acentos).
        alergias: alergias/intolerâncias GRAVES (bloqueio rígido). Ex.: ['camarão', 'lactose'].
        restricoes: restrições leves (penalizam a recomendação). Ex.: ['pimenta'].
        preferencias: gostos (pontuam a recomendação). Ex.: ['vegetariano', 'massa'].
        mesclar: True = soma às listas existentes; False = substitui as listas informadas.
    """
    nome = (nome or "").strip()
    if not nome:
        raise ErroNegocio("Informe o nome da pessoa.")
    with conexao() as c:
        _mesa(c, mesa_id, aberta=True)
        existente = next((p for p in pessoas_da_mesa(c, mesa_id) if normalizar(p["nome"]) == normalizar(nome)), None)
        novos = {"alergias": alergias, "restricoes": restricoes, "preferencias": preferencias}
        if existente is None:
            valores = {k: lista_limpa(v) for k, v in novos.items()}
            pid = c.execute(
                "INSERT INTO pessoas (mesa_id, nome, alergias, restricoes, preferencias) VALUES (?, ?, ?, ?, ?)",
                (mesa_id, nome, *(json.dumps(valores[k], ensure_ascii=False) for k in novos)),
            ).lastrowid
        else:
            pid = existente["id"]
            valores = {}
            for k, v in novos.items():
                if v is None:
                    valores[k] = existente[k]
                else:
                    valores[k] = lista_limpa(existente[k] + v) if mesclar else lista_limpa(v)
            c.execute(
                "UPDATE pessoas SET alergias = ?, restricoes = ?, preferencias = ? WHERE id = ?",
                (*(json.dumps(valores[k], ensure_ascii=False) for k in novos), pid),
            )
        return {"ok": True, "pessoa": {"id": pid, "nome": existente["nome"] if existente else nome, **valores}}


# ---------- itens ----------
@seguro
def adicionar_item(
    mesa_id: int,
    prato_id: str,
    quantidade: int = 1,
    pessoas: list[str] | None = None,
    compartilhado: bool = False,
) -> dict:
    """Adiciona um prato ao pedido em rascunho, com TRAVA DE ALERGIA em código.

    - Item individual: informe uma pessoa em `pessoas`.
    - Item compartilhado (`compartilhado=True` ou 2+ pessoas): se `pessoas` vazio, divide entre TODOS da mesa.
    - Se QUALQUER consumidor tiver alergia ao prato, o item é BLOQUEADO (trava coletiva).
    """
    if int(quantidade) < 1:
        raise ErroNegocio("A quantidade deve ser pelo menos 1.")
    with conexao() as c:
        _mesa(c, mesa_id, aberta=True)
        prato = obter_prato(c, prato_id)
        if not prato["disponivel"]:
            raise ErroNegocio(f"'{prato['nome']}' está indisponível no momento.", 409)
        todas = pessoas_da_mesa(c, mesa_id)
        if not todas:
            raise ErroNegocio("Cadastre ao menos uma pessoa na mesa antes de pedir (registrar_pessoa).")
        consumidores = _resolver_pessoas(c, mesa_id, pessoas) if pessoas else (todas if compartilhado else [])
        if not consumidores:
            raise ErroNegocio("Informe para quem é o item (campo `pessoas`).")
        eh_compartilhado = bool(compartilhado) or len(consumidores) > 1

        afetados = pessoas_em_conflito(prato, consumidores)
        if afetados:
            return {
                "ok": False,
                "bloqueado": True,
                "motivo": "ALERGIA",
                "erro": f"Item bloqueado por segurança alimentar: '{prato['nome']}' contém alérgenos incompatíveis.",
                "prato": {"id": prato["id"], "nome": prato["nome"], "alergenos": prato["alergenos"]},
                "pessoas_afetadas": afetados,
            }

        pedido_id = _pedido_rascunho(c, mesa_id)
        item_id = c.execute(
            "INSERT INTO itens_pedido (pedido_id, prato_id, quantidade, compartilhado, consumidores) VALUES (?, ?, ?, ?, ?)",
            (pedido_id, prato["id"], int(quantidade), int(eh_compartilhado), json.dumps([p["id"] for p in consumidores])),
        ).lastrowid
    return {
        "ok": True,
        "item_id": item_id,
        "prato": prato["nome"],
        "quantidade": int(quantidade),
        "valor_centavos": prato["preco_centavos"] * int(quantidade),
        "valor_formatado": brl(prato["preco_centavos"] * int(quantidade)),
        "compartilhado": eh_compartilhado,
        "consumidores": [p["nome"] for p in consumidores],
    }


@seguro
def remover_item(mesa_id: int, item_id: int) -> dict:
    """Remove um item do pedido em rascunho (itens já confirmados não podem ser removidos)."""
    with conexao() as c:
        _mesa(c, mesa_id, aberta=True)
        r = c.execute(
            "SELECT i.id, p.status FROM itens_pedido i JOIN pedidos p ON p.id = i.pedido_id"
            " WHERE i.id = ? AND p.mesa_id = ?",
            (item_id, mesa_id),
        ).fetchone()
        if r is None:
            raise ErroNegocio(f"Item {item_id} não encontrado nesta mesa.", 404)
        if r["status"] != "rascunho":
            raise ErroNegocio("Este item já foi confirmado e não pode ser removido.", 409)
        c.execute("DELETE FROM itens_pedido WHERE id = ?", (item_id,))
    return {"ok": True, "item_removido": item_id}


@seguro
def ver_pedido(mesa_id: int) -> dict:
    """Mostra todos os itens da mesa (rascunho e confirmados), consumidores e subtotal."""
    with conexao() as c:
        _mesa(c, mesa_id)
        nomes = {p["id"]: p["nome"] for p in pessoas_da_mesa(c, mesa_id)}
        itens = itens_da_mesa(c, mesa_id)
    for i in itens:
        i["consumidores"] = [nomes.get(pid, "?") for pid in i.pop("consumidores_ids")]
        i["valor_formatado"] = brl(i["valor_centavos"])
    subtotal = sum(i["valor_centavos"] for i in itens)
    return {"ok": True, "mesa_id": mesa_id, "itens": itens, "subtotal_centavos": subtotal, "subtotal_formatado": brl(subtotal)}


@seguro
def confirmar_pedido(mesa_id: int) -> dict:
    """Confirma o pedido em rascunho. Revalida TODOS os itens contra as alergias atuais antes de confirmar."""
    with conexao() as c:
        _mesa(c, mesa_id, aberta=True)
        r = c.execute("SELECT id FROM pedidos WHERE mesa_id = ? AND status = 'rascunho'", (mesa_id,)).fetchone()
        if r is None:
            raise ErroNegocio("Não há itens em rascunho para confirmar.", 409)
        pessoas = {p["id"]: p for p in pessoas_da_mesa(c, mesa_id)}
        conflitos_itens = []
        n = 0
        for i in itens_da_mesa(c, mesa_id):
            if i["pedido_id"] != r["id"]:
                continue
            n += 1
            prato = obter_prato(c, i["prato_id"])
            afetados = pessoas_em_conflito(prato, [pessoas[pid] for pid in i["consumidores_ids"] if pid in pessoas])
            if afetados:
                conflitos_itens.append({"item_id": i["item_id"], "prato": prato["nome"], "pessoas_afetadas": afetados})
        if n == 0:
            raise ErroNegocio("O pedido está vazio.", 409)
        if conflitos_itens:
            return {"ok": False, "bloqueado": True, "motivo": "ALERGIA",
                    "erro": "Há itens incompatíveis com as alergias atuais. Remova-os antes de confirmar.",
                    "itens_em_conflito": conflitos_itens}
        c.execute("UPDATE pedidos SET status = 'confirmado' WHERE id = ?", (r["id"],))
    return {"ok": True, "pedido_id": r["id"], "status": "confirmado", "itens_confirmados": n}
