# Prompts à donner à Opencode

Lancer Opencode dans ce dossier (`cd calculatrice && opencode`), puis envoyer les prompts
dans l'ordre. Attendre la fin de chaque étape et accepter les commandes que l'assistant
propose de lancer (création de fichiers, `pytest`). Garder une trace des échanges
(captures d'écran) pour la documentation du jalon.

Avant de commencer, créer l'environnement Python :

```bash
python3 -m venv .venv && . .venv/bin/activate
```

## Étape 1 : générer le module

```text
Crée une API REST de calculatrice avec FastAPI dans app/main.py, en respectant AGENTS.md.
Endpoints :
- GET /health renvoie {"status": "ok"}
- POST /add, /subtract, /multiply, /divide, /power reçoivent {"a": nombre, "b": nombre}
  et renvoient {"operation": "...", "a": ..., "b": ..., "result": ...}
- POST /sqrt reçoit {"a": nombre} et renvoie la racine carrée
- division par zéro et racine d'un nombre négatif : HTTP 400 avec {"detail": "message"}
Crée aussi app/__init__.py, requirements.txt (versions figées) et un README.md court
expliquant comment lancer l'API avec uvicorn.
```

## Étape 2 : générer la suite de tests

```text
Écris la suite de tests unitaires complète dans tests/test_main.py avec pytest et TestClient :
cas nominaux de chaque endpoint, nombres négatifs, décimaux, zéro, grands nombres,
division par zéro et racine négative (400), corps invalides ou champs manquants (422),
et /health. Utilise pytest.mark.parametrize pour éviter les répétitions.
Installe les dépendances avec pip install -r requirements.txt, lance python -m pytest -q
et corrige le code ou les tests jusqu'à ce que tout passe.
```

## Étape 3 : viser 100 % de couverture

```text
Lance python -m pytest --cov=app --cov-report=term-missing (installe pytest-cov si besoin).
Ajoute les tests manquants pour couvrir les lignes non testées, sans modifier le comportement de l'API.
```

## Étape 4 : conteneuriser l'API

```text
Écris un Dockerfile de production pour cette API : image python:3.13-slim, utilisateur
non root, installation des dépendances sans cache, uvicorn sur le port 8000, et un HEALTHCHECK
sur /health. Ajoute un .dockerignore (.venv, tests, reports, __pycache__).
```

## Étape 5 : analyse et correction

Lancer `./scan.sh` (hors d'Opencode), puis donner le résultat à l'assistant :

```text
Voici le rapport des outils d'analyse (ruff, bandit, pip-audit, trivy) :
<coller ici la sortie de ./scan.sh>
Corrige les problèmes signalés dans le code, le Dockerfile ou requirements.txt,
puis relance python -m pytest -q pour vérifier que rien n'est cassé.
```
