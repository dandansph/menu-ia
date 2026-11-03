"""Estado do grafo LangGraph do Garçom Virtual."""
from __future__ import annotations

from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class State(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]  # histórico da conversa (reducer: append)
    mesa_id: int                                         # injetado nas ferramentas; o LLM nunca o escolhe
    pessoas: list[dict]                                  # snapshot das pessoas da mesa (atualizado a cada passo)
    pessoa_atual: str | None                             # quem está falando (selecionado na interface)
    pedido: dict                                         # snapshot do pedido (atualizado a cada passo)
