# Consignes pour l'assistant de code

Projet : API REST de calculatrice en Python avec FastAPI.

## Structure attendue

- `app/__init__.py` (vide) et `app/main.py` : l'application FastAPI, objet `app`.
- `tests/test_main.py` : tests pytest avec `fastapi.testclient.TestClient`.
- `requirements.txt` : dépendances d'exécution et de test, versions figées avec `==`.
- `Dockerfile` : image de production de l'API.

## Règles

- Python 3.11 ou plus, annotations de type partout, modèles Pydantic pour les entrées et sorties.
- Aucune dépendance en dehors de fastapi, uvicorn, pydantic, pytest, pytest-cov et httpx.
- Erreurs métier renvoyées en HTTP 400 avec un message clair, jamais d'exception non gérée.
- Après chaque modification, lancer `python -m pytest -q` et corriger jusqu'à ce que tout passe.
- Ne pas modifier `opencode.json`, `AGENTS.md`, `PROMPTS.md` ni `scan.sh`.
