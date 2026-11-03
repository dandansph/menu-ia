"""Cálculo exato da conta: inteiros em centavos + Fraction + arredondamento pelo maior resto."""
from __future__ import annotations

from fractions import Fraction
from math import floor

from app.db.models import conexao
from app.tools.comum import ErroNegocio, brl, seguro
from app.tools.pedido import _mesa, itens_da_mesa, pessoas_da_mesa

TAXA_SERVICO_PADRAO = Fraction(10, 100)


def arredondar_meio_para_cima(x: Fraction) -> int:
    return floor(x + Fraction(1, 2))


def distribuir_maior_resto(exatos: list[Fraction], total: int) -> list[int]:
    """Distribui `total` (centavos inteiros) proporcionalmente a `exatos`, somando EXATAMENTE `total`.

    Arredonda tudo para baixo, calcula a sobra de centavos e a entrega aos maiores restos.
    Empate de resto: quem entrou primeiro na mesa (menor índice) recebe primeiro.
    """
    if not exatos:
        return []
    base = [floor(x) for x in exatos]
    sobra = total - sum(base)
    if sobra < 0:
        raise ValueError("total menor que a soma dos pisos")
    ordem = sorted(range(len(exatos)), key=lambda i: (-(exatos[i] - base[i]), i))
    for k in range(sobra):
        base[ordem[k % len(ordem)]] += 1
    return base


def calcular_conta(
    pessoas: list[dict],
    itens: list[dict],
    modo: str = "consumo",
    taxa: Fraction = TAXA_SERVICO_PADRAO,
) -> dict:
    """Núcleo puro (sem banco) do cálculo. `pessoas` em ordem de entrada; `itens` com consumidores_ids e valor_centavos."""
    if modo not in ("consumo", "igual"):
        raise ErroNegocio("modo deve ser 'consumo' ou 'igual'.")
    if not pessoas:
        raise ErroNegocio("Não há pessoas cadastradas na mesa.")
    idx = {p["id"]: i for i, p in enumerate(pessoas)}
    subtotal = sum(int(i["valor_centavos"]) for i in itens)

    if modo == "igual":
        exatos = [Fraction(subtotal, len(pessoas))] * len(pessoas)
    else:
        exatos = [Fraction(0)] * len(pessoas)
        for it in itens:
            donos = [d for d in it["consumidores_ids"] if d in idx]
            if not donos:
                raise ErroNegocio(f"Item {it.get('item_id')} sem consumidores válidos.")
            for d in donos:
                exatos[idx[d]] += Fraction(int(it["valor_centavos"]), len(donos))

    subs = distribuir_maior_resto(exatos, subtotal)
    servico_total = arredondar_meio_para_cima(subtotal * Fraction(taxa))
    servs = distribuir_maior_resto([x * Fraction(taxa) for x in exatos], servico_total)

    linhas = []
    for p, s, sv in zip(pessoas, subs, servs):
        linhas.append({
            "pessoa": p["nome"],
            "subtotal_centavos": s, "servico_centavos": sv, "total_centavos": s + sv,
            "subtotal_formatado": brl(s), "servico_formatado": brl(sv), "total_formatado": brl(s + sv),
        })
    total = subtotal + servico_total
    assert sum(l["total_centavos"] for l in linhas) == total, "invariante violada: soma das partes != total"
    return {
        "modo": modo,
        "taxa_servico_percentual": float(Fraction(taxa) * 100),
        "pessoas": linhas,
        "subtotal_centavos": subtotal, "servico_centavos": servico_total, "total_centavos": total,
        "subtotal_formatado": brl(subtotal), "servico_formatado": brl(servico_total), "total_formatado": brl(total),
    }


@seguro
def dividir_conta(mesa_id: int, modo: str = "consumo", taxa_servico_percentual: int = 10) -> dict:
    """Divide a conta da mesa ao centavo, com taxa de serviço e arredondamento pelo maior resto.

    Args:
        mesa_id: id da mesa.
        modo: 'consumo' (cada um paga o que consumiu; itens compartilhados divididos igualmente entre
              seus consumidores) ou 'igual' (total dividido igualmente entre todos).
        taxa_servico_percentual: padrão 10.
    """
    with conexao() as c:
        _mesa(c, mesa_id)
        pessoas = pessoas_da_mesa(c, mesa_id)
        itens = itens_da_mesa(c, mesa_id)
    if not itens:
        raise ErroNegocio("A mesa ainda não tem itens no pedido.", 409)
    return {"ok": True, "mesa_id": mesa_id, **calcular_conta(pessoas, itens, modo, Fraction(int(taxa_servico_percentual), 100))}
