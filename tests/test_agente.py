"""Teste do grafo LangGraph com um LLM roteirizado (sem rede): valida injeção de mesa_id e trava de alergia."""
import json

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from app.agent.graph import construir_agente, conversar
from app.db.seed import seed
from app.tools import pedido, recomendacao


class LLMFalso(GenericFakeChatModel):
    def bind_tools(self, *_, **__):
        return self


def chamada(ferramenta, /, **args):
    return AIMessage(content="", tool_calls=[{"name": ferramenta, "args": args, "id": f"c-{ferramenta}"}])


@pytest.fixture(autouse=True)
def banco(tmp_path, monkeypatch):
    monkeypatch.setenv("MENUAI_DB", str(tmp_path / "agente.db"))
    recomendacao._ULTIMOS_CANDIDATOS.clear()
    seed()


def test_agente_bloqueia_camarao_e_injeta_mesa_id():
    mesa = pedido.abrir_mesa()["mesa_id"]
    roteiro = iter([
        chamada("registrar_pessoa", nome="Ana", alergias=["camarão"]),
        chamada("adicionar_item", prato_id="p02", pessoas=["Ana"]),   # LLM tenta; o código bloqueia
        chamada("recomendar_pratos", categoria="entrada"),
        AIMessage(content="Não posso anotar o camarão por causa da sua alergia."),
    ])
    ag = construir_agente(llm=LLMFalso(messages=roteiro))
    r = conversar(mesa, "Sou a Ana, alérgica a camarão. Quero o camarão ao alho e óleo.", pessoa="Ana", agente=ag)
    assert "alergia" in r["resposta"]
    bloqueio = next(c for c in r["chamadas"] if c.get("ferramenta") == "adicionar_item" and "resultado" in c)
    assert bloqueio["resultado"]["bloqueado"] is True
    assert pedido.ver_pedido(mesa)["itens"] == []
    assert pedido.obter_mesa(mesa)["pessoas"][0]["alergias"] == ["camarão"]
    # o schema enviado ao LLM não expõe mesa_id nem state
    from app.agent.graph import FERRAMENTAS
    for t in FERRAMENTAS:
        props = t.tool_call_schema.model_json_schema().get("properties", {})
        assert "mesa_id" not in props and "state" not in props


def test_agente_apresenta_somente_candidatos_validos():
    mesa = pedido.abrir_mesa()["mesa_id"]
    pedido.registrar_pessoa(mesa, "Ana", alergias=["lactose"])
    roteiro = iter([
        chamada("recomendar_pratos", categoria="sobremesa"),
        chamada("apresentar_recomendacoes", escolhas=[
            {"prato_id": "p13", "justificativa": "sem lactose"},
            {"prato_id": "p11", "justificativa": "petit gâteau (contém lactose!)"},
        ]),
        AIMessage(content="Sugiro o sorvete vegano."),
    ])
    r = conversar(mesa, "Quero uma sobremesa", pessoa="Ana", agente=construir_agente(llm=LLMFalso(messages=roteiro)))
    assert [c["id"] for c in r["cartoes"]] == ["p13"]
    assert json.dumps(r["chamadas"]).count("p11") >= 1  # p11 aparece só como tentativa rejeitada
