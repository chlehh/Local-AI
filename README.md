# Chatbot RAG souverain pour le SIRT de l'IUT de Colmar

Groupe 2 · B.U.T. R&T 3e année, parcours SysAdmin & Cloud

Projet réalisé en binôme par [Mohamed-Amine Aanzour (@chlehh)](https://github.com/chlehh) et [Rayan Saoud (@Ryn-s)](https://github.com/Ryn-s).

Un chatbot qui répond aux questions des étudiants à partir de la documentation du **SIRT**
(Service Informatique Réseau et Télécommunications), en citant ses sources. Tout tourne sur une
VM de l'IUT, **sans aucune API externe** : les données ne sortent pas de l'établissement et
il n'y a pas de facturation au token.

Mots-clés : Docker, Ollama, Open WebUI, RAG, ChromaDB, FastAPI, Opencode, métriques.

---

## Sommaire

1. [Architecture](#1-architecture)
2. [Contenu du dépôt](#2-contenu-du-dépôt)
3. [Déploiement pas à pas](#3-déploiement-pas-à-pas)
4. [Guide d'utilisation](#4-guide-dutilisation)
5. [Benchmark (LLM et embeddings)](#5-benchmark-llm-et-embeddings)
6. [Tests et qualité du code](#6-tests-et-qualité-du-code)
7. [Choix techniques et sécurité](#7-choix-techniques-et-sécurité)
8. [Dépannage](#8-dépannage)
9. [Annexes : socle du jalon 1](#9-annexes--socle-du-jalon-1)

---

## 1. Architecture

```mermaid
flowchart LR
    U["Étudiant<br/>(navigateur)"] -->|":3000"| W["Open WebUI<br/>interface de chat"]
    U -->|":8001 (tunnel SSH)"| P["Page de test<br/>rag/index.html"]
    W -->|"modèle « assistant sirt »<br/>RAG intégré"| O
    W -->|"API compatible OpenAI<br/>/v1/chat/completions"| A
    P --> A["rag-api (FastAPI)<br/>/ask · /v1/*"]
    A -->|"1. vectoriser la question"| O["Ollama<br/>bge-m3 + LLM"]
    A -->|"2. chercher les passages"| C[("ChromaDB<br/>base vectorielle")]
    A -->|"3. générer la réponse"| O
    I["ingest.py"] -->|"découpe + vecteurs"| C
    D["rag/docs<br/>85 documents<br/>(.md, .pdf, .docx)"] --> I
```

Tous les services tournent dans Docker Compose, sur un réseau interne `ia-net`.

| Service | Rôle | Port publié |
|---|---|---|
| `ollama` | moteur d'inférence : LLM (llama3.1, mistral…) et modèle d'embedding `bge-m3` | 127.0.0.1:11434 |
| `chromadb` | base vectorielle : stocke les morceaux de documents et leurs vecteurs | 127.0.0.1:8000 |
| `rag-api` | notre API FastAPI : pipeline RAG, page web, API compatible OpenAI | 127.0.0.1:8001 |
| `open-webui` | interface de chat pour les utilisateurs | 3000 |

**Comment une question est traitée (pipeline RAG) :**

1. La question est transformée en vecteur par `bge-m3`, un modèle d'embedding multilingue servi par Ollama.
2. ChromaDB renvoie les 4 morceaux de documentation les plus proches (similarité cosinus).
3. Le LLM reçoit une consigne stricte : répondre en français uniquement à partir de ces extraits,
   sinon dire « Je ne trouve pas cette information dans la documentation du SIRT ».
4. L'API renvoie la réponse, les sources (titre et lien de la page du SIRT) et des mesures :
   temps de chaque étape, tokens par seconde.

**Deux interfaces sont disponibles :**

- **Open WebUI** : le modèle `assistant sirt` utilise le RAG intégré d'Open WebUI, avec la base de
  connaissances « docs sirt » (voir 4.1). Les modèles `rag-sirt-*` passent par notre API.
- **Page de test** (`http://localhost:8001`) : notre frontend minimal, qui affiche la réponse,
  les sources et les métriques.

## 2. Contenu du dépôt

```
socle-ia/
├── docker-compose.yml        Ollama + Open WebUI + ChromaDB + rag-api
├── docker-compose.gpu.yml    surcouche GPU NVIDIA (optionnelle)
├── .env.example              réglages : versions, mémoire, modèles, clé secrète
├── rag/                      pipeline RAG, API et frontend
│   ├── docs/sirt/            10 pages du site du SIRT (.md) + sources.csv
│   ├── docs/yoann/           75 documents du corpus de Yoann (.md, .pdf, .docx), en 5 thèmes
│   ├── ingest.py             ingestion : lecture md/pdf/docx, découpage, vectorisation, ChromaDB
│   ├── api.py                API FastAPI : /ask, /health, /v1/models, /v1/chat/completions
│   ├── index.html            frontend de test
│   ├── Dockerfile            image de rag-api
│   └── tests/                tests unitaires (pytest)
├── benchmark_rag/            benchmark du RAG : embeddings + LLM
│   ├── questions.json        33 questions, avec document attendu et mots-clés
│   ├── bench_rag.py          mesures, graphiques PNG et rapport Markdown
│   └── results/<date>/       résultats (rapport.md, CSV, graphiques, réponses)
├── benchmark/                benchmark brut des LLM (jalon 1)
├── scripts/                  installation de Docker, téléchargement des modèles
├── modelfiles/               modèle dédié à Opencode (contexte 64k)
└── calculatrice/             projet Opencode du jalon 1
```

**Corpus (85 documents) :**

| Dossier | Contenu | Origine |
|---|---|---|
| `rag/docs/sirt/` | 10 pages du site du SIRT (Wi-Fi, VPN, comptes, mot de passe, login court, messagerie, emploi du temps, E-bulletin, impression confidentielle, tickets) | site `sirt.iutcolmar.uha.fr`, pages récupérées une à une le 7/12/2026, texte repris à l'identique, URL dans l'en-tête et dans `sources.csv` |
| `rag/docs/yoann/` | 75 documents en 5 thèmes : services numériques, vie étudiante et administration, formation BUT R&T, fiches TP, procédures du secrétariat | corpus partagé par Yoann ; documents **générés** à partir des rubriques du SIRT, au format .md, .pdf et .docx |

Les documents du corpus de Yoann n'étant pas des pages officielles, certains détails peuvent
différer du site (par exemple le nom du réseau Wi-Fi invité). Chaque morceau indexé porte donc
une métadonnée `origine` (« site SIRT » ou « corpus Yoann »). Le LLM reçoit cette origine avec
les extraits, et la consigne lui demande de privilégier le site SIRT en cas de contradiction. Les
sources affichées indiquent aussi l'origine. Aucun téléchargement automatisé n'a été fait sur le site
du SIRT, comme demandé par M. Drouhin.

## 3. Déploiement pas à pas

Toutes les commandes se lancent **sur la VM** (Debian 13, 16 vCPU, 64 Go de RAM, sans GPU),
depuis le dossier `socle-ia`.

### 3.1 Récupérer le dépôt

```bash
sudo apt install -y git
git clone https://github.com/chlehh/Local-AI.git
cd Local-AI/socle-ia
```

### 3.2 Installer Docker

```bash
su -c "bash scripts/install_docker.sh $USER"     # puis se déconnecter / reconnecter
```

### 3.3 Configurer

```bash
cp .env.example .env
sed -i "s/^WEBUI_SECRET_KEY=.*/WEBUI_SECRET_KEY=$(openssl rand -hex 32)/" .env
nano .env        # vérifier OLLAMA_MEM_LIMIT (RAM de la VM moins ~3 Go)
```

`.env` contient la clé secrète d'Open WebUI : il est exclu du dépôt par `.gitignore`.
Ne jamais l'afficher ni le partager.

### 3.4 Lancer les services

```bash
docker compose up -d --build
docker compose ps            # les 4 services doivent être "healthy" (1 à 2 minutes)
```

### 3.5 Télécharger les modèles

```bash
./scripts/pull_models.sh     # LLM + modèles d'embedding (~20 Go)
```

### 3.6 Indexer la documentation dans ChromaDB

```bash
docker compose run --rm rag-api python ingest.py docs
```

Sortie attendue : `Total : 85 documents, 276 morceaux, … (modèle bge-m3, vecteurs de dimension 1024)`.
Compter quelques minutes sur CPU. Pour n'indexer que le site du SIRT : `python ingest.py docs/sirt`
(10 documents, 48 morceaux). À relancer après chaque ajout ou modification de document dans `rag/docs`.
Après une modification, reconstruire d'abord l'image avec `docker compose build rag-api`.

### 3.7 Vérifier

```bash
curl -s http://127.0.0.1:8001/health
curl -s -X POST http://127.0.0.1:8001/ask -H "Content-Type: application/json" \
  -d '{"question": "Comment se connecter au Wi-Fi avec un iPhone ?"}' | python3 -m json.tool
```

### 3.8 Accès depuis un PC

Les ports 8001 et 11434 ne sont publiés que sur la VM (127.0.0.1). La VM étant derrière le NAT
Proxmox, il faut passer par un tunnel SSH ou une redirection de port fournie par les encadrants :

```bash
ssh -L 3000:localhost:3000 -L 8001:localhost:8001 toto@<IP de la VM>
```

Ensuite, ouvrir `http://localhost:3000` (Open WebUI) et `http://localhost:8001` (page de test).

## 4. Guide d'utilisation

### 4.1 Open WebUI avec le RAG intégré (modèle « assistant sirt »)

Configuration, à faire une seule fois, avec le compte administrateur :

1. **Panneau d'administration → Réglages → Documents → Embedding** : moteur `Ollama`, modèle `bge-m3`, puis **Enregistrer**.
2. **Espace de travail → Connaissances → Créer** : `docs sirt`, puis **+ → Téléverser un dossier** → `rag/docs/sirt`, et une seconde fois → `rag/docs/yoann`. Open WebUI lit aussi les PDF et les Word.
3. **Espace de travail → Modèles → Créer** : nom `assistant sirt`, modèle de base `llama3.1:8b`,
   connaissance `docs sirt`, prompt système (consigne : répondre uniquement à partir des
   documents, sinon « je ne trouve pas cette information… »).
4. Dans **Réglages avancés** du modèle, mettre **Appel de fonction = « Déprécié »**, puis **Enregistrer & Mettre à jour**.

> **Point important, constaté pendant le projet :** dans Open WebUI v0.11, le mode d'appel de
> fonction par défaut est le mode « natif ». La base de connaissances devient alors un *outil* que
> le modèle doit décider d'appeler, et llama3.1:8b ne l'appelle pas : il répond de mémoire, sans
> source. Avec le mode « Déprécié », Open WebUI fait la recherche **avant** chaque réponse et
> injecte les passages dans le prompt. La réponse affiche alors « 1 Source ».

Utilisation : **Nouvelle conversation**, choisir `assistant sirt`, poser la question. Cliquer
sur « Source » sous la réponse pour voir le passage utilisé.

### 4.2 Open WebUI avec notre pipeline (modèles « rag-sirt-* »)

Le compose déclare `rag-api` comme connexion OpenAI d'Open WebUI
(`OPENAI_API_BASE_URL=http://rag-api:8001/v1`). Les modèles **rag-sirt-llama3.1**,
**rag-sirt-mistral** et **rag-sirt-qwen3.5** apparaissent alors dans la liste. Ils utilisent notre
pipeline (ChromaDB + FastAPI) et ajoutent les sources et les métriques à la fin de chaque réponse.

S'ils n'apparaissent pas, la base d'Open WebUI a gardé l'ancienne configuration. Il faut alors
ajouter la connexion à la main : **Panneau d'administration → Réglages → Connexions → API
OpenAI → +**, URL `http://rag-api:8001/v1`, clé `sk-local-rag`.

### 4.3 API REST

| Méthode | Route | Rôle |
|---|---|---|
| GET | `/health` | état du service |
| GET | `/` | page de test (frontend) |
| POST | `/ask` | `{"question": "...", "model": "llama3.1:8b", "top_k": 4}` → réponse, sources, métriques |
| GET | `/v1/models` | liste des modèles RAG (format OpenAI) |
| POST | `/v1/chat/completions` | chat au format OpenAI, en flux ou non |
| GET | `/docs` | documentation interactive (Swagger) |

Exemple de réponse de `/ask` :

```json
{
  "reponse": "Pour vous connecter au Wi-Fi avec un iPhone, il faut installer le profil eduroam…",
  "sources": [{"titre": "Se connecter au Wi-Fi de l'UHA", "url": "https://sirt.iutcolmar.uha.fr/se-connecter-au-wi-fi-de-luha/", "origine": "site SIRT"}],
  "metriques": {"modele": "llama3.1:8b", "embedding_ms": 120, "recherche_ms": 18, "llm_s": 19.8,
                "total_s": 20.0, "tokens_reponse": 42, "tokens_par_s": 13.0}
}
```

### 4.4 Ajouter des documents

1. Déposer le fichier (`.md`, `.pdf` ou `.docx`) dans `rag/docs/` ou un sous-dossier. Pour un `.md`,
   on peut ajouter un en-tête `titre:` / `source:` ; sinon, le titre est lu dans le document.
2. Reconstruire et réindexer : `docker compose build rag-api && docker compose run --rm rag-api python ingest.py docs`.
3. Dans Open WebUI, ajouter le fichier à la connaissance `docs sirt`.

## 5. Benchmark (LLM et embeddings)

```bash
cd benchmark_rag
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python bench_rag.py --quick      # essai : 8 questions (~10 min sur CPU)
python bench_rag.py --pull       # complet : 3 embeddings × 33 questions, 4 LLM × 33 questions (~1 h 30)
```

Résultats dans `benchmark_rag/results/<date>/` :

| Fichier | Contenu |
|---|---|
| `rapport.md` | **rapport de benchmark** : protocole, tableaux, graphiques |
| `emb_qualite.png`, `emb_temps.png`, `emb_indexation.png` | comparaison des modèles d'embedding |
| `llm_vitesse.png`, `llm_temps.png`, `llm_qualite.png`, `llm_memoire.png` | comparaison des LLM |
| `embeddings.csv`, `llm.csv` | les mesures |
| `reponses_<modele>.md` | toutes les réponses, pour juger la qualité à la main |

**Mesures :**

| Domaine | Mesures |
|---|---|
| Embeddings | hit@1 et hit@4 (le bon document est-il retrouvé ?), MRR, temps de vectorisation, temps d'indexation |
| LLM, performance | TTFT (temps avant le premier mot), temps total, vitesse de génération (tokens/s), mémoire du modèle |
| LLM, qualité | mots-clés attendus présents dans la réponse, refus correct des questions hors sujet, faux refus |

Protocole fixe : température 0, seed 42, contexte 8192, top 4, mêmes passages pour tous les LLM.
Ne pas utiliser la VM pendant les mesures.

## 6. Tests et qualité du code

```bash
cd rag
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q                   # 13 tests : lecture md/pdf/docx, découpage, corpus, API (Ollama et ChromaDB simulés)
```

L'analyse statique et la sécurité utilisent les mêmes outils qu'au jalon 1 :
`ruff check rag`, `bandit -r rag`, `trivy fs rag` et `trivy image socle-ia/rag-api:1.0`.

## 7. Choix techniques et sécurité

| Sujet | Choix | Pourquoi |
|---|---|---|
| Embedding | `bge-m3` (1024 dimensions, multilingue) | corpus en français ; à comparer à `nomic-embed-text` et `mxbai-embed-large` dans le benchmark |
| LLM par défaut | `llama3.1:8b` | bon compromis qualité/vitesse sur CPU (à confirmer par le benchmark) |
| Découpage | morceaux de 800 caractères, chevauchement de 100, titre ajouté à chaque morceau ; les pages PDF sans ligne vide sont recoupées par lignes puis par phrases | documents courts ; le titre améliore la recherche |
| Formats | Markdown (en-tête YAML facultatif), PDF (pypdf), Word (python-docx) ; le bandeau « Université de Haute-Alsace » répété en tête des documents est retiré | le corpus de Yoann mélange les trois formats |
| Fiabilité des sources | métadonnée `origine` + consigne « privilégie le site SIRT » | le corpus de Yoann est généré |
| Base vectorielle | ChromaDB 0.6.3, distance cosinus, volume persistant | simple, en conteneur, client Python officiel |
| Anti-hallucination | consigne stricte + température 0 + phrase de refus imposée | le chatbot doit dire quand il ne sait pas |
| Mémoire Ollama | `OLLAMA_MAX_LOADED_MODELS=2` | garde le LLM et `bge-m3` chargés ; sinon chaque question recharge un modèle (27 s mesurées) |
| Contexte | `num_ctx` 8192 | les 4 passages et la consigne font environ 1 000 tokens |
| Exposition réseau | Ollama, ChromaDB et rag-api sur 127.0.0.1 uniquement | aucune authentification sur ces API |
| Conteneurs | versions figées, healthchecks, limites mémoire, `no-new-privileges`, utilisateur non root pour rag-api, rotation des journaux | déploiement reproductible et durci |
| Secrets | `.env` hors dépôt, clé Open WebUI obligatoire | la clé ne doit jamais être publiée |
| Développement | code écrit avec l'aide d'Opencode, branché sur un modèle local (`qwen3.5-opencode`) | aucun code envoyé à un service externe |

**Limites connues :**
- Sur CPU, une réponse prend 15 à 40 s, surtout à cause de la lecture du prompt (environ 1 000 tokens).
- Les 75 documents du corpus de Yoann sont générés : leurs détails (tarifs, noms de serveurs) sont à vérifier.
- Une partie des pages du site du SIRT vise le personnel (VPN, impression).
- Les procédures illustrées par des captures sur le site perdent leurs images.

## 8. Dépannage

| Problème | Solution |
|---|---|
| `assistant sirt` répond sans source | Réglages avancés du modèle : Appel de fonction = « Déprécié » (voir 4.1) |
| Première question très lente (≈ 30 s d'embedding) | `OLLAMA_MAX_LOADED_MODELS=2` dans `.env`, puis `docker compose up -d` |
| `/ask` renvoie 503 « collection vide » | lancer l'ingestion (3.6) |
| `/ask` renvoie 404 « modèle introuvable » | `docker compose exec ollama ollama pull <modèle>` |
| Modèles `rag-sirt-*` absents d'Open WebUI | ajouter la connexion OpenAI à la main (4.2) |
| `go-yaml … did not find expected key` | indentation cassée lors d'un collage dans nano : repartir du fichier du dépôt |
| `address already in use` sur 11434 | `sudo systemctl disable --now ollama` (Ollama natif encore actif) |
| Conteneur tué (code 137) | augmenter `OLLAMA_MEM_LIMIT` ou prendre un modèle plus petit |

## 9. Annexes : socle du jalon 1

Le socle du jalon 1 est toujours dans le dépôt :
- `benchmark/bench.py` : benchmark brut des LLM (TTFT, débit, mémoire, CPU) ;
- `calculatrice/` : projet Opencode (API FastAPI générée avec un modèle local, tests, `scan.sh`
  pour Ruff, Bandit, pip-audit et Trivy) ;
- `docker-compose.gpu.yml` et `scripts/install_nvidia_toolkit.sh` : passage en mode GPU NVIDIA.
  Il suffit de décommenter `COMPOSE_FILE` dans `.env`.
