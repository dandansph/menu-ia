"""API FastAPI do MenuAI. Execução: uvicorn app.api:app --port 8000"""
from __future__ import annotations

from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException, Query  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from app.db.models import RAIZ, conexao  # noqa: E402
from app.db.seed import seed_se_vazio  # noqa: E402
from app.tools import conta, pedido  # noqa: E402
from app.tools.alergenos import ALERGENOS_BASE  # noqa: E402
from app.tools.cardapio import listar_pratos  # noqa: E402


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed_se_vazio()
    yield


app = FastAPI(title="MenuAI — Garçom Virtual", version="1.0.0", lifespan=lifespan)


class PessoaIn(BaseModel):
    nome: str = Field(min_length=1, max_length=60)
    alergias: list[str] = []
    restricoes: list[str] = []
    preferencias: list[str] = []


class MensagemIn(BaseModel):
    texto: str = Field(min_length=1, max_length=2000)
    pessoa: str | None = None


def _ok(res: dict) -> dict:
    """Converte o retorno {'ok': False, ...} das ferramentas em erro HTTP."""
    if res.get("ok", True):
        return res
    raise HTTPException(status_code=res.get("codigo", 400), detail=res.get("erro", "Erro"))


@app.post("/mesas", status_code=201)
def abrir_mesa() -> dict:
    return _ok(pedido.abrir_mesa())


@app.get("/mesas/{mesa_id}")
def obter_mesa(mesa_id: int) -> dict:
    return _ok(pedido.obter_mesa(mesa_id))


@app.post("/mesas/{mesa_id}/fechar")
def fechar_mesa(mesa_id: int) -> dict:
    return _ok(pedido.fechar_mesa(mesa_id))


@app.post("/mesas/{mesa_id}/pessoas", status_code=201)
def cadastrar_pessoa(mesa_id: int, p: PessoaIn) -> dict:
    return _ok(pedido.registrar_pessoa(mesa_id, p.nome, p.alergias, p.restricoes, p.preferencias, mesclar=False))


@app.post("/mesas/{mesa_id}/mensagens")
def enviar_mensagem(mesa_id: int, m: MensagemIn) -> dict:
    _ok(pedido.obter_mesa(mesa_id))
    from app.agent.graph import conversar  # import tardio: a API sobe mesmo sem LLM configurado

    try:
        r = conversar(mesa_id, m.texto, m.pessoa)
    except Exception as e:  # chave ausente, rede, limite de taxa...
        raise HTTPException(status_code=503, detail=f"Agente indisponível: {type(e).__name__}: {e}") from e
    return {"resposta": r["resposta"], "cartoes": r["cartoes"], "ferramentas": [c["ferramenta"] for c in r["chamadas"] if "args" in c]}


@app.get("/mesas/{mesa_id}/pedido")
def ver_pedido(mesa_id: int) -> dict:
    return _ok(pedido.ver_pedido(mesa_id))


@app.get("/mesas/{mesa_id}/conta")
def ver_conta(mesa_id: int, modo: str = Query("consumo", pattern="^(consumo|igual)$")) -> dict:
    return _ok(conta.dividir_conta(mesa_id, modo))


@app.get("/cardapio")
def cardapio() -> dict:
    with conexao() as c:
        return {"pratos": listar_pratos(c), "alergenos": ALERGENOS_BASE}


app.mount("/", StaticFiles(directory=RAIZ / "static", html=True), name="static")
