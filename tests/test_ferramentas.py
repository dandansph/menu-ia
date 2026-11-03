"""Testes das regras determinísticas: conta (centavos/maior resto), trava de alergia e recomendação."""
import random
from fractions import Fraction

import pytest

from app.db.seed import seed
from app.tools import conta, pedido, recomendacao
from app.tools.alergenos import conflitos
from app.tools.cardapio import buscar_cardapio, detalhar_prato
from app.tools.comum import brl


@pytest.fixture(autouse=True)
def banco(tmp_path, monkeypatch):
    monkeypatch.setenv("MENUAI_DB", str(tmp_path / "teste.db"))
    recomendacao._ULTIMOS_CANDIDATOS.clear()
    seed()


@pytest.fixture
def mesa():
    return pedido.abrir_mesa()["mesa_id"]


def cadastrar(mesa_id, nome, **kw):
    r = pedido.registrar_pessoa(mesa_id, nome, **kw)
    assert r["ok"], r
    return r


# ---------- dinheiro ----------
def test_precos_sao_inteiros_em_centavos():
    pratos = buscar_cardapio(apenas_disponiveis=False)["pratos"]
    assert len(pratos) >= 12
    assert all(isinstance(p["preco_centavos"], int) for p in pratos)
    assert detalhar_prato("p05")["prato"]["preco_centavos"] == 6890
    assert brl(6890) == "R$ 68,90" and brl(123456) == "R$ 1.234,56" and brl(5) == "R$ 0,05"


# ---------- maior resto ----------
def test_maior_resto_soma_exata():
    r = conta.distribuir_maior_resto([Fraction(10, 3)] * 3, 10)
    assert sum(r) == 10 and sorted(r) == [3, 3, 4]


def test_maior_resto_empate_prioriza_ordem_de_entrada():
    assert conta.distribuir_maior_resto([Fraction(1, 3)] * 3, 1) == [1, 0, 0]
    assert conta.distribuir_maior_resto([Fraction(2, 3)] * 3, 2) == [1, 1, 0]


def test_maior_resto_premia_maior_fracao():
    assert conta.distribuir_maior_resto([Fraction(11, 10), Fraction(19, 10)], 3) == [1, 2]


def test_conta_item_compartilhado_dividido_por_3(mesa):
    for n in ("Ana", "Bruno", "Carla"):
        cadastrar(mesa, n)
    assert pedido.adicionar_item(mesa, "p05", 1, compartilhado=True)["ok"]  # R$ 68,90
    c = conta.dividir_conta(mesa, "consumo")
    assert c["subtotal_centavos"] == 6890
    assert c["servico_centavos"] == 689           # 10%
    assert c["total_centavos"] == 7579
    assert [p["subtotal_centavos"] for p in c["pessoas"]] == [2297, 2297, 2296]  # 6890/3 = 2296,67
    assert sum(p["total_centavos"] for p in c["pessoas"]) == 7579


def test_conta_por_consumo_mistura_individual_e_compartilhado(mesa):
    for n in ("Ana", "Bruno"):
        cadastrar(mesa, n)
    pedido.adicionar_item(mesa, "p07", 1, pessoas=["Ana"])          # 39,00
    pedido.adicionar_item(mesa, "p14", 2, pessoas=["Bruno"])        # 24,00
    pedido.adicionar_item(mesa, "p11", 1, compartilhado=True)       # 28,00 -> 14,00 cada
    c = conta.dividir_conta(mesa, "consumo")
    assert [p["subtotal_centavos"] for p in c["pessoas"]] == [5300, 3800]
    assert c["total_centavos"] == 9100 + 910


def test_conta_igual(mesa):
    for n in ("Ana", "Bruno", "Carla"):
        cadastrar(mesa, n)
    pedido.adicionar_item(mesa, "p07", 1, pessoas=["Ana"])
    pedido.adicionar_item(mesa, "p05", 1, pessoas=["Bruno"])
    c = conta.dividir_conta(mesa, "igual")
    assert c["subtotal_centavos"] == 10790
    assert sum(p["subtotal_centavos"] for p in c["pessoas"]) == 10790
    totais = [p["total_centavos"] for p in c["pessoas"]]
    assert sum(totais) == c["total_centavos"] == 10790 + 1079
    assert max(totais) - min(totais) <= 2   # centavos de subtotal e de serviço são distribuídos separadamente


def test_conta_soma_sempre_fecha_ao_centavo():
    rng = random.Random(42)
    for _ in range(300):
        n = rng.randint(1, 7)
        pessoas = [{"id": i + 1, "nome": f"P{i}"} for i in range(n)]
        itens = []
        for k in range(rng.randint(1, 8)):
            donos = rng.sample([p["id"] for p in pessoas], rng.randint(1, n))
            itens.append({"item_id": k, "valor_centavos": rng.randint(1, 20000), "consumidores_ids": donos})
        for modo in ("consumo", "igual"):
            r = conta.calcular_conta(pessoas, itens, modo)
            assert sum(p["subtotal_centavos"] for p in r["pessoas"]) == r["subtotal_centavos"]
            assert sum(p["servico_centavos"] for p in r["pessoas"]) == r["servico_centavos"]
            assert sum(p["total_centavos"] for p in r["pessoas"]) == r["total_centavos"]
            assert all(isinstance(p["total_centavos"], int) and p["total_centavos"] >= 0 for p in r["pessoas"])


def test_conta_sem_itens_retorna_erro(mesa):
    cadastrar(mesa, "Ana")
    assert conta.dividir_conta(mesa)["ok"] is False


# ---------- alérgenos ----------
@pytest.mark.parametrize("alergia,prato_id", [
    ("camarão", "p02"), ("Camarao", "p02"), ("frutos do mar", "p02"), ("alergia a crustáceos", "p02"),
    ("lactose", "p05"), ("leite", "p05"), ("leite", "p12"), ("intolerância a lactose", "p10"),
    ("glúten", "p07"), ("trigo", "p07"), ("amendoim", "p09"), ("nozes", "p16"), ("ovos", "p11"),
    ("peixe", "p06"), ("salmão", "p06"), ("gergelim", "p10"),
])
def test_conflitos_detecta_alergias_e_sinonimos(alergia, prato_id):
    prato = detalhar_prato(prato_id)["prato"]
    assert conflitos(prato, [alergia]) == [alergia]


def test_conflitos_nao_gera_falso_positivo_em_prato_seguro():
    suco = detalhar_prato("p14")["prato"]
    sorvete = detalhar_prato("p13")["prato"]
    todas = ["gluten", "lactose", "leite", "ovo", "amendoim", "castanhas", "soja", "peixe", "crustaceos", "gergelim"]
    assert conflitos(suco, todas) == [] and conflitos(sorvete, todas) == []


def test_conflito_via_ingrediente_mesmo_sem_alergeno_declarado():
    prato = {"alergenos": [], "ingredientes": ["molho de camarão seco"]}
    assert conflitos(prato, ["camarão"]) == ["camarão"]


def test_trava_individual_bloqueia_alergia_a_camarao(mesa):
    cadastrar(mesa, "Ana", alergias=["camarão"])
    r = pedido.adicionar_item(mesa, "p02", 1, pessoas=["Ana"])
    assert r["ok"] is False and r["bloqueado"] is True and r["motivo"] == "ALERGIA"
    assert r["pessoas_afetadas"][0]["pessoa"] == "Ana"
    assert pedido.ver_pedido(mesa)["itens"] == []


def test_trava_coletiva_em_item_compartilhado(mesa):
    cadastrar(mesa, "Ana")
    cadastrar(mesa, "Bruno", alergias=["lactose"])
    r = pedido.adicionar_item(mesa, "p05", 1, compartilhado=True)
    assert r["ok"] is False and [a["pessoa"] for a in r["pessoas_afetadas"]] == ["Bruno"]
    # a Ana, sozinha, pode pedir o mesmo prato
    assert pedido.adicionar_item(mesa, "p05", 1, pessoas=["Ana"])["ok"] is True
    # e dois consumidores explícitos também ativam a trava coletiva
    assert pedido.adicionar_item(mesa, "p05", 1, pessoas=["Ana", "Bruno"])["ok"] is False


def test_adicionar_exige_pessoa_prato_valido_e_disponivel(mesa):
    assert pedido.adicionar_item(mesa, "p07", 1, pessoas=["Ana"])["ok"] is False        # sem pessoas cadastradas
    cadastrar(mesa, "Ana")
    assert pedido.adicionar_item(mesa, "p07", 1)["ok"] is False                          # sem dono
    assert pedido.adicionar_item(mesa, "p07", 1, pessoas=["Zé"])["ok"] is False         # pessoa desconhecida
    assert pedido.adicionar_item(mesa, "p99", 1, pessoas=["Ana"])["ok"] is False        # prato inexistente
    assert pedido.adicionar_item(mesa, "p17", 1, pessoas=["Ana"])["ok"] is False        # indisponível
    assert pedido.adicionar_item(mesa, "p07", 0, pessoas=["Ana"])["ok"] is False        # quantidade inválida


def test_confirmar_revalida_alergias_novas(mesa):
    cadastrar(mesa, "Ana")
    pedido.adicionar_item(mesa, "p02", 1, pessoas=["Ana"])
    cadastrar(mesa, "Ana", alergias=["camarão"], mesclar=True)       # alergia declarada depois do pedido
    r = pedido.confirmar_pedido(mesa)
    assert r["ok"] is False and r["bloqueado"] is True
    item_id = r["itens_em_conflito"][0]["item_id"]
    assert pedido.remover_item(mesa, item_id)["ok"]
    pedido.adicionar_item(mesa, "p07", 1, pessoas=["Ana"])
    assert pedido.confirmar_pedido(mesa)["ok"] is True
    assert pedido.remover_item(mesa, 2)["ok"] is False               # confirmado não sai


def test_mesa_fechada_nao_aceita_itens(mesa):
    cadastrar(mesa, "Ana")
    pedido.fechar_mesa(mesa)
    assert pedido.adicionar_item(mesa, "p07", 1, pessoas=["Ana"])["ok"] is False


def test_registrar_pessoa_mesclar_e_substituir(mesa):
    cadastrar(mesa, "Ana", alergias=["soja"])
    r = cadastrar(mesa, "ana", alergias=["ovo"], mesclar=True)
    assert r["pessoa"]["alergias"] == ["soja", "ovo"]
    r = cadastrar(mesa, "Ana", alergias=["peixe"])
    assert r["pessoa"]["alergias"] == ["peixe"]
    assert len(pedido.obter_mesa(mesa)["pessoas"]) == 1


# ---------- recomendação ----------
def test_recomendacao_remove_alergenos_e_indisponiveis(mesa):
    cadastrar(mesa, "Ana", alergias=["lactose", "camarão"])
    cadastrar(mesa, "Bruno", alergias=["glúten"])
    r = recomendacao.recomendar_pratos(mesa)
    ids = [c["id"] for c in r["candidatos"]]
    assert 0 < len(ids) <= 10
    assert "p17" not in ids                                           # indisponível
    for proibido in ("p01", "p02", "p05", "p10", "p11", "p12", "p18", "p07"):
        assert proibido not in ids
    for c in r["candidatos"]:
        assert not conflitos(c, ["lactose", "camarão", "glúten"])


def test_recomendacao_pontua_preferencias_e_restricoes(mesa):
    cadastrar(mesa, "Ana", preferencias=["vegetariano"], restricoes=["picante"])
    r = recomendacao.recomendar_pratos(mesa, categoria="principal")
    ids = [c["id"] for c in r["candidatos"]]
    assert ids.index("p04") < ids.index("p09")    # vegetariano (+2) vence vegetariano+picante (+2-1)
    assert ids.index("p09") < ids.index("p08")    # +1 vence 0
    pontos = {c["id"]: c["pontuacao"] for c in r["candidatos"]}
    assert pontos["p04"] == 2 and pontos["p09"] == 1 and pontos["p08"] == 0


def test_recomendacao_limita_a_10_candidatos(mesa):
    cadastrar(mesa, "Ana")
    assert len(recomendacao.recomendar_pratos(mesa)["candidatos"]) == 10


def test_validacao_rejeita_ids_fora_dos_10(mesa):
    cadastrar(mesa, "Ana", alergias=["camarão"])
    cands = [c["id"] for c in recomendacao.recomendar_pratos(mesa, categoria="bebida")["candidatos"]]
    assert "p05" not in cands
    r = recomendacao.validar_recomendacao(mesa, [
        {"prato_id": cands[0], "justificativa": "ok"},
        {"prato_id": "p05", "justificativa": "inventado pelo LLM"},        # existe, mas não foi oferecido
        {"prato_id": "p02", "justificativa": "camarão proibido"},
        {"prato_id": "zzz", "justificativa": "inexistente"},
    ])
    assert [p["id"] for p in r["pratos"]] == [cands[0]]
    assert len(r["rejeitadas"]) == 3


def test_validacao_limita_a_3_escolhas(mesa):
    cadastrar(mesa, "Ana")
    cands = [c["id"] for c in recomendacao.recomendar_pratos(mesa)["candidatos"]]
    r = recomendacao.validar_recomendacao(mesa, [{"prato_id": i, "justificativa": "x"} for i in cands[:5]])
    assert len(r["pratos"]) == 3 and len(r["rejeitadas"]) == 2


def test_validacao_exige_recomendar_antes(mesa):
    cadastrar(mesa, "Ana")
    r = recomendacao.validar_recomendacao(mesa, [{"prato_id": "p07", "justificativa": "x"}])
    assert r["pratos"] == []


def test_buscar_cardapio_sem_lactose_filtra_em_codigo():
    r = buscar_cardapio(sem_alergenos=["lactose"])
    ids = {p["id"] for p in r["pratos"]}
    assert "p05" not in ids and "p12" not in ids and "p07" in ids and "p17" not in ids
