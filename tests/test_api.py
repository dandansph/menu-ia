"""Smoke test da API (sem LLM): mesas, pessoas, pedido, conta e estáticos."""
import pytest
from fastapi.testclient import TestClient

from app.tools import pedido


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setenv("MENUAI_DB", str(tmp_path / "api.db"))
    from app.api import app

    with TestClient(app) as c:  # dispara o lifespan (seed)
        yield c


def test_fluxo_basico(cli):
    mesa = cli.post("/mesas").json()["mesa_id"]
    r = cli.post(f"/mesas/{mesa}/pessoas", json={"nome": "Ana", "alergias": ["camarão"]})
    assert r.status_code == 201
    cli.post(f"/mesas/{mesa}/pessoas", json={"nome": "Bruno"})
    assert pedido.adicionar_item(mesa, "p02", 1, pessoas=["Ana"])["ok"] is False
    assert pedido.adicionar_item(mesa, "p05", 1, compartilhado=True)["ok"] is True
    p = cli.get(f"/mesas/{mesa}/pedido").json()
    assert p["subtotal_centavos"] == 6890
    c = cli.get(f"/mesas/{mesa}/conta?modo=consumo").json()
    assert c["total_centavos"] == 7579 and [x["total_centavos"] for x in c["pessoas"]] == [3790, 3789]
    assert cli.get(f"/mesas/{mesa}/conta?modo=xx").status_code == 422
    assert cli.get("/mesas/999").status_code == 404
    assert cli.post(f"/mesas/{mesa}/fechar").json()["status"] == "fechada"
    assert cli.post(f"/mesas/{mesa}/pessoas", json={"nome": "Carla"}).status_code == 409


def test_estatico_e_cardapio(cli):
    assert "MenuAI" in cli.get("/").text
    assert len(cli.get("/cardapio").json()["pratos"]) >= 12
