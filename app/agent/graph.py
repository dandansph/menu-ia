"""Agente ReAct (LangGraph): LLM decide ferramentas; todas as regras críticas rodam em Python."""
from __future__ import annotations

import json
import os
from typing import Annotated, Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import InjectedState, ToolNode, tools_condition
from pydantic import BaseModel, Field

from app.agent.prompts import SYSTEM_PROMPT, montar_contexto
from app.agent.state import State
from app.tools import cardapio as t_cardapio
from app.tools import conta as t_conta
from app.tools import pedido as t_pedido
from app.tools import recomendacao as t_rec

Estado = Annotated[dict, InjectedState]  # injetado pelo ToolNode; NÃO aparece no schema enviado ao LLM


def _json(d: dict) -> str:
    return json.dumps(d, ensure_ascii=False)


class Escolha(BaseModel):
    prato_id: str = Field(description="id do prato (ex.: 'p04'), obrigatoriamente um dos candidatos de recomendar_pratos")
    justificativa: str = Field(description="uma frase curta explicando por que combina com a mesa")


# ---------------------------------------------------------------------------
# Ferramentas expostas ao LLM. `mesa_id` vem SEMPRE do estado, nunca do LLM.
# ---------------------------------------------------------------------------
@tool
def buscar_cardapio(categoria: str | None = None, tag: str | None = None, sem_alergenos: list[str] | None = None) -> str:
    """Lista o cardápio. Filtros opcionais: categoria ('entrada','principal','sobremesa','bebida'),
    tag ('vegetariano','vegano','picante','mais-vendido','leve'...) e sem_alergenos (ex.: ['lactose'])."""
    return _json(t_cardapio.buscar_cardapio(categoria, tag, sem_alergenos))


@tool
def detalhar_prato(prato_id: str) -> str:
    """Detalhes de um prato: ingredientes, alérgenos, tags, preço e disponibilidade."""
    return _json(t_cardapio.detalhar_prato(prato_id))


@tool
def registrar_pessoa(
    nome: str,
    state: Estado,
    alergias: list[str] | None = None,
    restricoes: list[str] | None = None,
    preferencias: list[str] | None = None,
) -> str:
    """Cadastra uma pessoa na mesa ou ACRESCENTA alergias (graves, bloqueio rígido), restrições leves e preferências
    a uma pessoa já cadastrada. Use sempre que o cliente mencionar alergia/intolerância/gosto."""
    return _json(t_pedido.registrar_pessoa(state["mesa_id"], nome, alergias, restricoes, preferencias, mesclar=True))


@tool
def recomendar_pratos(state: Estado, pessoas: list[str] | None = None, categoria: str | None = None) -> str:
    """Retorna até 10 candidatos JÁ FILTRADOS (sem alérgenos/indisponíveis) e ranqueados.
    Depois escolha até 3 e chame apresentar_recomendacoes. `pessoas` vazio = todos da mesa."""
    return _json(t_rec.recomendar_pratos(state["mesa_id"], pessoas, categoria))


@tool
def apresentar_recomendacoes(escolhas: list[Escolha], state: Estado) -> str:
    """Apresenta ao cliente até 3 pratos escolhidos entre os candidatos de recomendar_pratos, com justificativas.
    O código valida que os ids pertencem à lista de candidatos."""
    return _json(t_rec.validar_recomendacao(state["mesa_id"], [e.model_dump() for e in escolhas]))


@tool
def adicionar_item(
    prato_id: str,
    state: Estado,
    quantidade: int = 1,
    pessoas: list[str] | None = None,
    compartilhado: bool = False,
) -> str:
    """Adiciona prato ao pedido. `pessoas`: nomes de quem vai consumir. `compartilhado=true` sem `pessoas` divide
    entre TODOS da mesa. A trava de alergia coletiva é aplicada pelo código; se retornar bloqueado, não insista."""
    return _json(t_pedido.adicionar_item(state["mesa_id"], prato_id, quantidade, pessoas, compartilhado))


@tool
def remover_item(item_id: int, state: Estado) -> str:
    """Remove um item (pelo item_id mostrado em ver_pedido) do pedido ainda não confirmado."""
    return _json(t_pedido.remover_item(state["mesa_id"], item_id))


@tool
def ver_pedido(state: Estado) -> str:
    """Mostra os itens do pedido da mesa, consumidores e subtotal."""
    return _json(t_pedido.ver_pedido(state["mesa_id"]))


@tool
def confirmar_pedido(state: Estado) -> str:
    """Confirma o pedido em rascunho (só quando o cliente pedir). O código revalida as alergias."""
    return _json(t_pedido.confirmar_pedido(state["mesa_id"]))


@tool
def dividir_conta(state: Estado, modo: str = "consumo") -> str:
    """Divide a conta ao centavo com 10% de serviço. modo='consumo' (cada um paga o que consumiu) ou 'igual'."""
    return _json(t_conta.dividir_conta(state["mesa_id"], modo))


FERRAMENTAS = [
    buscar_cardapio, detalhar_prato, registrar_pessoa, recomendar_pratos, apresentar_recomendacoes,
    adicionar_item, remover_item, ver_pedido, confirmar_pedido, dividir_conta,
]


# ---------------------------------------------------------------------------
# Grafo
# ---------------------------------------------------------------------------
def criar_llm() -> Any:
    """LLM do agente com temperature=0 (estabilidade na chamada de ferramentas). Configurável por ambiente."""
    from langchain.chat_models import init_chat_model

    return init_chat_model(
        os.getenv("MENUAI_MODEL", "claude-haiku-5-5"),
        model_provider=os.getenv("MENUAI_PROVIDER", "anthropic"),
        temperature=0,
    )


def construir_agente(llm: Any | None = None, checkpointer: Any | None = None):
    """Compila o StateGraph: START -> agente -> (tools_condition) -> tools -> agente ... -> END."""
    llm_com_ferramentas = (llm or criar_llm()).bind_tools(FERRAMENTAS)

    def agente(state: State) -> dict:
        mesa_id = state["mesa_id"]
        pessoas = t_pedido.obter_mesa(mesa_id).get("pessoas", [])  # sempre fresco do banco
        pedido = t_pedido.ver_pedido(mesa_id)
        contexto = montar_contexto(mesa_id, state.get("pessoa_atual"), pessoas, pedido)
        sistema = SystemMessage(SYSTEM_PROMPT.format(contexto=contexto))
        resposta = llm_com_ferramentas.invoke([sistema, *state["messages"]])
        return {"messages": [resposta], "pessoas": pessoas, "pedido": pedido}

    g = StateGraph(State)
    g.add_node("agente", agente)
    g.add_node("tools", ToolNode(FERRAMENTAS))
    g.add_edge(START, "agente")
    g.add_conditional_edges("agente", tools_condition)  # tool_calls -> "tools"; senão -> END
    g.add_edge("tools", "agente")
    return g.compile(checkpointer=checkpointer or MemorySaver())


_AGENTE = None


def get_agente():
    global _AGENTE
    if _AGENTE is None:
        _AGENTE = construir_agente()
    return _AGENTE


# ---------------------------------------------------------------------------
# Utilitário de alto nível usado pela API e pelo avaliador
# ---------------------------------------------------------------------------
def _texto(msg: AIMessage) -> str:
    if isinstance(msg.content, str):
        return msg.content
    return "".join(b.get("text", "") for b in msg.content if isinstance(b, dict) and b.get("type") == "text")


def conversar(mesa_id: int, texto: str, pessoa: str | None = None, agente: Any | None = None) -> dict:
    """Envia uma mensagem ao agente (memória por mesa via thread_id) e devolve resposta, cartões e log de ferramentas."""
    ag = agente or get_agente()
    cfg = {"configurable": {"thread_id": f"mesa-{mesa_id}"}}
    res = ag.invoke(
        {"messages": [HumanMessage(texto)], "mesa_id": mesa_id, "pessoa_atual": pessoa},
        cfg,
    )
    msgs = res["messages"]
    ultimo = max(i for i, m in enumerate(msgs) if isinstance(m, HumanMessage))
    novas = msgs[ultimo + 1:]

    cartoes: list[dict] = []
    chamadas: list[dict] = []
    for m in novas:
        if isinstance(m, AIMessage):
            for tc in m.tool_calls:
                chamadas.append({"ferramenta": tc["name"], "args": tc["args"]})
        elif isinstance(m, ToolMessage):
            try:
                dados = json.loads(m.content if isinstance(m.content, str) else _texto(m))
            except (ValueError, TypeError):
                continue
            chamadas.append({"ferramenta": m.name, "resultado": dados})
            if m.name in ("apresentar_recomendacoes", "buscar_cardapio") and dados.get("ok"):
                cartoes = dados["pratos"][:12]  # a última lista exibida no turno vence
            elif m.name == "detalhar_prato" and dados.get("ok"):
                cartoes = [dados["prato"]]
    finais = [m for m in novas if isinstance(m, AIMessage) and not m.tool_calls]
    resposta = _texto(finais[-1]).strip() if finais else ""
    return {"resposta": resposta or "Desculpe, não consegui responder agora. Pode repetir?", "cartoes": cartoes, "chamadas": chamadas}
