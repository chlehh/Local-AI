# API du chatbot RAG du SIRT (FastAPI)
#
# Routes :
#   GET  /                     -> petite page web pour tester
#   GET  /health               -> verifie que l'API tourne (utilise par Docker)
#   POST /ask                  -> {"question": "..."} renvoie la reponse, les sources et des mesures
#   GET  /v1/models            -> liste des modeles, au format OpenAI (pour Open WebUI)
#   POST /v1/chat/completions  -> meme chose que /ask mais au format OpenAI (pour Open WebUI)

import json
import os
import time

import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

import ingest  # on reutilise la vectorisation et la connexion a ChromaDB

OLLAMA_URL = ingest.OLLAMA_URL
LLM_MODEL = os.getenv("LLM_MODEL", "llama3.1:8b")
TOP_K = 4  # nombre de morceaux donnes au LLM

# Consigne donnee au LLM : il doit repondre seulement avec la doc
CONSIGNE = (
    "Tu es l'assistant du SIRT (service informatique de l'IUT de Colmar). "
    "Réponds en français UNIQUEMENT à partir des extraits fournis. "
    "Donne directement la réponse complète (étapes numérotées si c'est une procédure). "
    "Ne parle jamais des « extraits » dans ta réponse. "
    "Si la réponse n'est pas dans les extraits, réponds seulement : « Je ne trouve pas cette information "
    "dans la documentation du SIRT. » N'invente rien (ni adresse, ni procédure). "
    "En cas de contradiction entre extraits, privilégie ceux dont l'origine est « site SIRT »."
)

# Modeles affiches dans Open WebUI -> modele Ollama vraiment utilise
MODELES_RAG = {
    "rag-sirt-llama3.1": "llama3.1:8b",
    "rag-sirt-mistral": "mistral:7b-instruct",
    "rag-sirt-qwen3.5": "qwen3.5:4b",
}

app = FastAPI(title="Chatbot RAG SIRT")


def repondre(question, modele=LLM_MODEL):
    """Le coeur du RAG : question -> vecteur -> recherche dans ChromaDB -> reponse du LLM."""
    debut = time.time()

    # 1) on transforme la question en vecteur
    vecteur = ingest.vectoriser(question)[0]
    t_embedding = time.time()

    # 2) on cherche les morceaux les plus proches dans ChromaDB
    try:
        col = ingest.client_chroma().get_collection(ingest.COLLECTION)
        res = col.query(query_embeddings=[vecteur], n_results=TOP_K)
    except Exception as e:
        raise HTTPException(503, f"ChromaDB pas dispo ou vide (lancer ingest.py) : {e}")
    morceaux = res["documents"][0]
    infos = res["metadatas"][0]
    t_recherche = time.time()

    # 3) on donne les morceaux + la question au LLM
    extraits = ""
    for i, (texte, info) in enumerate(zip(morceaux, infos), start=1):
        extraits += f"[Extrait {i} - {info['titre']} - {info['origine']}]\n{texte}\n\n"

    r = requests.post(f"{OLLAMA_URL}/api/chat", timeout=600, json={
        "model": modele,
        "stream": False,
        "options": {"temperature": 0, "num_ctx": 8192},  # temperature 0 = reponse stable
        "messages": [
            {"role": "system", "content": CONSIGNE},
            {"role": "user", "content": f"Extraits :\n{extraits}Question : {question}"},
        ],
    })
    if r.status_code == 404:
        raise HTTPException(404, f"Modele {modele} pas installe dans Ollama")
    r.raise_for_status()
    resultat = r.json()
    fin = time.time()

    # Si deux extraits viennent du meme doc, on affiche le lien une seule fois
    sources = []
    for info in infos:
        source = {"titre": info["titre"], "url": info["source"], "origine": info["origine"]}
        if source not in sources:
            sources.append(source)

    # quelques mesures pour le benchmark (Ollama donne les durees en nanosecondes)
    nb_tokens = resultat.get("eval_count", 0)
    duree_generation = resultat.get("eval_duration", 0) / 1e9
    return {
        "reponse": resultat["message"]["content"],
        "sources": sources,
        "metriques": {
            "modele": modele,
            "embedding_ms": round((t_embedding - debut) * 1000),
            "recherche_ms": round((t_recherche - t_embedding) * 1000),
            "llm_s": round(fin - t_recherche, 1),
            "total_s": round(fin - debut, 1),
            "tokens_reponse": nb_tokens,
            "tokens_par_s": round(nb_tokens / duree_generation, 1) if duree_generation else 0,
        },
    }


# ---------- Routes simples ----------

class Question(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    model: str = LLM_MODEL


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/")
def page():
    return FileResponse(os.path.join(os.path.dirname(__file__), "index.html"))


@app.post("/ask")
def ask(q: Question):
    return repondre(q.question, q.model)


# ---------- Routes au format OpenAI, pour brancher Open WebUI ----------

@app.get("/v1/models")
def models():
    liste = [{"id": nom, "object": "model", "owned_by": "sirt"} for nom in MODELES_RAG]
    return {"object": "list", "data": liste}


@app.post("/v1/chat/completions")
def chat_completions(body: dict):
    nom = body.get("model", "rag-sirt-llama3.1")
    modele = MODELES_RAG.get(nom, LLM_MODEL)

    # On part de la fin pour trouver la derniere question
    question = ""
    for message in reversed(body.get("messages", [])):
        if message.get("role") == "user":
            question = message.get("content", "")
            break
    if isinstance(question, list):  # Open WebUI envoie parfois une liste de morceaux de texte
        question = " ".join(p.get("text", "") for p in question)
    if len(question.strip()) < 3:
        raise HTTPException(400, "Question vide")

    res = repondre(question, modele)

    # on ajoute les sources et les mesures sous la reponse
    texte = res["reponse"]
    if "Je ne trouve pas" not in texte:
        texte += "\n\n**Sources :**\n"
        for s in res["sources"]:
            if s["url"].startswith("http"):
                texte += f"- [{s['titre']}]({s['url']})\n"
            else:
                texte += f"- {s['titre']} ({s['origine']})\n"
    m = res["metriques"]
    texte += f"\n<sub>{m['modele']} - {m['total_s']} s - {m['tokens_par_s']} tokens/s</sub>"

    message = {"role": "assistant", "content": texte}

    # Open WebUI demande souvent la reponse "en flux" (stream) : on envoie tout d'un coup puis [DONE]
    if body.get("stream"):
        def flux():
            morceau = {"object": "chat.completion.chunk", "model": nom,
                       "choices": [{"index": 0, "delta": message, "finish_reason": "stop"}]}
            yield f"data: {json.dumps(morceau, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(flux(), media_type="text/event-stream")

    return {"object": "chat.completion", "model": nom,
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}]}
