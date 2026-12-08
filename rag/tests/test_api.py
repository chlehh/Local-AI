# Tests de l'API : on remplace repondre() par une fausse reponse, donc pas besoin d'Ollama ni de ChromaDB
import api
from fastapi.testclient import TestClient

FAUSSE_REPONSE = {
    "reponse": "Installez le profil eduroam.",
    "sources": [{"titre": "Se connecter au Wi-Fi de l'UHA", "url": "https://sirt.example/wifi",
                 "origine": "site SIRT"}],
    "metriques": {"modele": "llama3.1:8b", "total_s": 1.0, "tokens_par_s": 12.0},
}


def client(monkeypatch):
    monkeypatch.setattr(api, "repondre", lambda question, modele=api.LLM_MODEL: FAUSSE_REPONSE)
    return TestClient(api.app)


def test_health(monkeypatch):
    assert client(monkeypatch).get("/health").json() == {"status": "ok"}


def test_ask(monkeypatch):
    r = client(monkeypatch).post("/ask", json={"question": "Wi-Fi iPhone ?"})
    assert r.status_code == 200
    assert r.json()["sources"][0]["url"] == "https://sirt.example/wifi"


def test_ask_question_trop_courte(monkeypatch):
    assert client(monkeypatch).post("/ask", json={"question": "a"}).status_code == 422


def test_models_openai(monkeypatch):
    ids = [m["id"] for m in client(monkeypatch).get("/v1/models").json()["data"]]
    assert "rag-sirt-llama3.1" in ids


def test_chat_completions(monkeypatch):
    r = client(monkeypatch).post("/v1/chat/completions", json={
        "model": "rag-sirt-llama3.1", "messages": [{"role": "user", "content": "Wi-Fi iPhone ?"}]})
    texte = r.json()["choices"][0]["message"]["content"]
    assert "eduroam" in texte and "Sources" in texte


def test_chat_completions_stream(monkeypatch):
    r = client(monkeypatch).post("/v1/chat/completions", json={
        "model": "rag-sirt-llama3.1", "stream": True, "messages": [{"role": "user", "content": "Wi-Fi iPhone ?"}]})
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.text.strip().endswith("data: [DONE]")
