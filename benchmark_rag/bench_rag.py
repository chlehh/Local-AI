# Benchmark du chatbot RAG du SIRT
#
# Partie A - modeles d'embedding : chaque modele indexe les docs, puis on regarde
#            si la recherche retrouve le bon document pour chaque question (et en combien de temps).
# Partie B - LLM : chaque LLM repond aux questions avec les memes extraits.
#            On mesure le temps, la vitesse (tokens/s), la memoire et la qualite des reponses.
#
# Lancement (depuis benchmark_rag/, avec le venv active) :
#   python bench_rag.py --quick   -> essai rapide (quelques questions)
#   python bench_rag.py --pull    -> complet, telecharge les modeles qui manquent (~1h30 sur CPU)
#
# Resultats dans results/<date>/ : fichiers CSV, graphiques PNG, rapport.md et toutes les reponses

import argparse
import csv
import json
import statistics
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import requests

ICI = Path(__file__).resolve().parent  # dossier benchmark_rag
sys.path.insert(0, str(ICI.parent / "rag"))
import ingest  # noqa: E402  meme lecture, meme decoupage et meme vectorisation que l'API

DOCS = ICI.parent / "rag" / "docs"
OLLAMA = ingest.OLLAMA_URL
TOP_K = 4

MODELES_EMBEDDING = ["bge-m3", "nomic-embed-text", "mxbai-embed-large"]
MODELES_LLM = ["llama3.1:8b", "mistral:7b-instruct", "qwen3.5:4b", "phi3:mini"]

# meme consigne que dans l'API
CONSIGNE = (
    "Tu es l'assistant du SIRT (service informatique de l'IUT de Colmar). "
    "Réponds en français UNIQUEMENT à partir des extraits fournis. "
    "Donne directement la réponse complète (étapes numérotées si c'est une procédure). "
    "Ne parle jamais des « extraits » dans ta réponse. "
    "Si la réponse n'est pas dans les extraits, réponds seulement : « Je ne trouve pas cette information "
    "dans la documentation du SIRT. » N'invente rien (ni adresse, ni procédure). "
    "En cas de contradiction entre extraits, privilégie ceux dont l'origine est « site SIRT »."
)


def sans_accents(texte):
    """'Contrôle' -> 'controle', pour comparer les mots-cles facilement."""
    return unicodedata.normalize("NFKD", texte.lower()).encode("ascii", "ignore").decode()


def moyenne(valeurs):
    valeurs = [v for v in valeurs if v is not None]
    return round(statistics.mean(valeurs), 2) if valeurs else None


def mediane(valeurs):
    valeurs = [v for v in valeurs if v is not None]
    return round(statistics.median(valeurs), 2) if valeurs else None


def nom_collection(modele):
    """'nomic-embed-text' -> 'bench_nomic_embed_text' (ChromaDB n'aime pas certains caracteres)."""
    return "bench_" + "".join(c if c.isalnum() else "_" for c in modele)


def ecrire_csv(fichier, lignes):
    if lignes:
        with open(fichier, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=lignes[0].keys())
            w.writeheader()
            w.writerows(lignes)


def verifier_modeles(modeles, telecharger):
    """Garde seulement les modeles installes dans Ollama (ou les telecharge avec --pull)."""
    installes = [m["name"] for m in requests.get(f"{OLLAMA}/api/tags").json()["models"]]
    ok = []
    for m in modeles:
        if m in installes or m + ":latest" in installes:
            ok.append(m)
        elif telecharger:
            print(f"Telechargement de {m}...")
            requests.post(f"{OLLAMA}/api/pull", json={"model": m, "stream": False}, timeout=3600)
            ok.append(m)
        else:
            print(f"{m} n'est pas installe, on le saute (ajouter --pull)")
    return ok


# ---------- Partie A : modeles d'embedding ----------

def bench_embeddings(modeles, questions):
    resultats = []
    for modele in modeles:
        print(f"\n[Embedding] {modele}")
        stats = ingest.indexer(DOCS, collection=nom_collection(modele), modele=modele, afficher=False)
        print(f"  {stats['morceaux']} morceaux indexes en {stats['duree_s']} s")
        col = ingest.client_chroma().get_collection(nom_collection(modele))
        ingest.vectoriser("test", modele)  # premier appel pour charger le modele en memoire

        rangs, temps = [], []
        for q in questions:
            if q["hors_sujet"]:
                continue  # pas de bon document a retrouver pour ces questions
            debut = time.time()
            vecteur = ingest.vectoriser(q["question"], modele)[0]
            temps.append((time.time() - debut) * 1000)

            res = col.query(query_embeddings=[vecteur], n_results=TOP_K)
            fichiers_trouves = [m["fichier"] for m in res["metadatas"][0]]
            # rang du bon document : 1 = premier resultat, None = pas dans les resultats
            if q["source_attendue"] in fichiers_trouves:
                rangs.append(fichiers_trouves.index(q["source_attendue"]) + 1)
            else:
                rangs.append(None)

        resultats.append({
            "modele": modele,
            "dimension": stats["dimension"],
            "indexation_s": stats["duree_s"],
            "hit@1": moyenne([1 if r == 1 else 0 for r in rangs]),          # bon doc en 1er
            f"hit@{TOP_K}": moyenne([1 if r else 0 for r in rangs]),        # bon doc dans les 4 premiers
            "MRR": moyenne([1 / r if r else 0 for r in rangs]),             # 1 = toujours 1er
            "embedding_ms": mediane(temps),
        })
        print("  ", resultats[-1])
    return resultats


# ---------- Partie B : LLM ----------

def demander(modele, messages):
    """Pose la question a Ollama en mode flux pour mesurer le temps avant le 1er mot (TTFT)."""
    corps = {"model": modele, "messages": messages, "stream": True, "think": False,
             "options": {"temperature": 0, "seed": 42, "num_ctx": 8192, "num_predict": 400}}
    debut = time.time()
    r = requests.post(f"{OLLAMA}/api/chat", json=corps, stream=True, timeout=900)
    if r.status_code == 400:  # certains modeles ne connaissent pas l'option "think"
        del corps["think"]
        debut = time.time()
        r = requests.post(f"{OLLAMA}/api/chat", json=corps, stream=True, timeout=900)
    r.raise_for_status()

    texte, ttft, stats = "", None, {}
    for ligne in r.iter_lines():
        if not ligne:
            continue
        d = json.loads(ligne)
        mot = d.get("message", {}).get("content", "")
        if mot and ttft is None:
            ttft = time.time() - debut
        texte += mot
        if d.get("done"):
            stats = d  # le dernier message contient les stats d'Ollama
    return texte, ttft, time.time() - debut, stats


def memoire(modele):
    """Memoire prise par le modele charge (en Go), d'apres Ollama."""
    for m in requests.get(f"{OLLAMA}/api/ps").json().get("models", []):
        if m["name"].startswith(modele):
            return round(m["size"] / 1e9, 1)
    return None


def bench_llm(modeles, questions, dossier):
    # les extraits sont cherches une seule fois avec bge-m3, et sont les memes pour tous les LLM
    col = ingest.client_chroma().get_collection(nom_collection("bge-m3"))
    extraits = {}
    for q in questions:
        res = col.query(query_embeddings=ingest.vectoriser(q["question"]), n_results=TOP_K)
        texte = ""
        for morceau, info in zip(res["documents"][0], res["metadatas"][0]):
            texte += f"[Extrait - {info['titre']} - {info['origine']}]\n{morceau}\n\n"
        extraits[q["id"]] = texte

    resultats = []
    for modele in modeles:
        print(f"\n[LLM] {modele}")
        demander(modele, [{"role": "user", "content": "Bonjour"}])  # chargement du modele
        lignes, reponses = [], f"# Reponses de {modele}\n\n"

        for q in questions:
            messages = [{"role": "system", "content": CONSIGNE},
                        {"role": "user", "content": f"Extraits :\n{extraits[q['id']]}Question : {q['question']}"}]
            texte, ttft, total, stats = demander(modele, messages)

            reponse = sans_accents(texte)
            refus = "je ne trouve pas" in reponse
            trouves = [k for k in q["mots_cles"] if sans_accents(k) in reponse]
            duree_gen = stats.get("eval_duration", 0) / 1e9
            lignes.append({
                "id": q["id"],
                "hors_sujet": q["hors_sujet"],
                "ttft_s": ttft,
                "total_s": total,
                "tokens_par_s": stats.get("eval_count", 0) / duree_gen if duree_gen else None,
                "mots_cles": len(trouves) / len(q["mots_cles"]) if q["mots_cles"] else None,
                "refus": 1 if refus else 0,
            })
            print(f"  {q['id']} {total:5.1f} s  mots-cles {len(trouves)}/{len(q['mots_cles'])}  refus {refus}")
            reponses += f"## {q['id']} - {q['question']}\n\n{texte.strip()}\n\n*{total:.1f} s*\n\n"

        (dossier / f"reponses_{nom_collection(modele)[6:]}.md").write_text(reponses, encoding="utf-8")
        dans_sujet = [x for x in lignes if not x["hors_sujet"]]
        hors_sujet = [x for x in lignes if x["hors_sujet"]]
        resultats.append({
            "modele": modele,
            "memoire_go": memoire(modele),
            "ttft_s": mediane([x["ttft_s"] for x in lignes]),
            "total_s": mediane([x["total_s"] for x in lignes]),
            "tokens_par_s": mediane([x["tokens_par_s"] for x in lignes]),
            "mots_cles": moyenne([x["mots_cles"] for x in dans_sujet]),
            "refus_hors_sujet": moyenne([x["refus"] for x in hors_sujet]),  # ideal : 1
            "faux_refus": moyenne([x["refus"] for x in dans_sujet]),        # ideal : 0
        })
        print("  ", resultats[-1])
    return resultats


# ---------- Graphiques et rapport ----------

def graphique(dossier, fichier, titre, resultats, colonnes, unite):
    """Diagramme en barres : un groupe par modele, une barre par colonne."""
    import matplotlib
    matplotlib.use("Agg")  # pas besoin d'ecran
    import matplotlib.pyplot as plt

    noms = [r["modele"] for r in resultats]
    largeur = 0.8 / len(colonnes)
    fig, ax = plt.subplots(figsize=(8, 4))
    for i, col in enumerate(colonnes):
        valeurs = [r[col] or 0 for r in resultats]
        positions = [x + i * largeur for x in range(len(noms))]
        barres = ax.bar(positions, valeurs, largeur, label=col)
        ax.bar_label(barres, fmt="%g", fontsize=8)
    ax.set_xticks([x + largeur * (len(colonnes) - 1) / 2 for x in range(len(noms))], noms)
    ax.set_title(titre)
    ax.set_ylabel(unite)
    ax.legend()
    fig.tight_layout()
    fig.savefig(dossier / fichier)
    plt.close(fig)
    return f"### {titre}\n\n![{titre}]({fichier})\n\n"


def tableau(resultats):
    """Transforme une liste de dictionnaires en tableau Markdown."""
    cles = list(resultats[0].keys())
    lignes = ["| " + " | ".join(cles) + " |", "|" + "---|" * len(cles)]
    for r in resultats:
        lignes.append("| " + " | ".join(str(r[c]) for c in cles) + " |")
    return "\n".join(lignes)


def rapport(dossier, questions, emb, llm):
    texte = "# Rapport de benchmark du chatbot RAG SIRT\n\n"
    texte += f"Date : {datetime.now():%d/%m/%Y %H:%M}\n\n"
    texte += "## Protocole\n\n"
    texte += (f"- Corpus : {len(ingest.lister_docs(DOCS))} documents (10 pages du site SIRT + corpus de Yoann), "
              f"morceaux de {ingest.TAILLE} caracteres.\n")
    texte += (f"- {len(questions)} questions dont {sum(q['hors_sujet'] for q in questions)} hors sujet "
              "(le modele doit repondre qu'il ne sait pas).\n")
    texte += f"- Recherche des {TOP_K} morceaux les plus proches (distance cosinus) dans ChromaDB.\n"
    texte += "- LLM : temperature 0, contexte 8192 tokens, 400 tokens max par reponse.\n\n"
    texte += "| Mesure | Signification |\n|---|---|\n"
    texte += "| hit@1 / hit@4 | part des questions ou le bon document est 1er / dans les 4 premiers |\n"
    texte += "| MRR | moyenne de 1/rang du bon document (1 = toujours 1er) |\n"
    texte += "| ttft_s | temps avant le premier mot de la reponse |\n"
    texte += "| tokens_par_s | vitesse d'ecriture du modele |\n"
    texte += "| mots_cles | part des mots attendus presents dans la reponse |\n"
    texte += "| refus_hors_sujet | le modele refuse bien les questions hors sujet (ideal 1) |\n"
    texte += "| faux_refus | le modele refuse alors que la reponse est dans la doc (ideal 0) |\n\n"

    if emb:
        texte += "## Modeles d'embedding\n\n" + tableau(emb) + "\n\n"
        texte += graphique(dossier, "emb_qualite.png", "Embeddings : qualite de la recherche", emb,
                           ["hit@1", f"hit@{TOP_K}", "MRR"], "score (0 a 1)")
        texte += graphique(dossier, "emb_temps.png", "Embeddings : temps pour vectoriser une question", emb,
                           ["embedding_ms"], "ms")
        texte += graphique(dossier, "emb_indexation.png", "Embeddings : temps d'indexation du corpus", emb,
                           ["indexation_s"], "s")
    if llm:
        texte += "\n## Modeles de langage (LLM)\n\n" + tableau(llm) + "\n\n"
        texte += graphique(dossier, "llm_vitesse.png", "LLM : vitesse de generation", llm,
                           ["tokens_par_s"], "tokens/s")
        texte += graphique(dossier, "llm_temps.png", "LLM : temps de reponse (mediane)", llm,
                           ["ttft_s", "total_s"], "s")
        texte += graphique(dossier, "llm_qualite.png", "LLM : qualite des reponses", llm,
                           ["mots_cles", "refus_hors_sujet", "faux_refus"], "taux (0 a 1)")
        texte += graphique(dossier, "llm_memoire.png", "LLM : memoire utilisee", llm, ["memoire_go"], "Go")

    (dossier / "rapport.md").write_text(texte, encoding="utf-8")


# ---------- Programme principal ----------

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--quick", action="store_true", help="seulement quelques questions")
    p.add_argument("--pull", action="store_true", help="telecharger les modeles manquants")
    p.add_argument("--sans-embedding", action="store_true", help="sauter la partie A")
    p.add_argument("--sans-llm", action="store_true", help="sauter la partie B")
    args = p.parse_args()

    questions = json.loads((ICI / "questions.json").read_text(encoding="utf-8"))
    if args.quick:
        # 1 question sur 4 + 2 questions hors sujet
        questions = [q for q in questions if not q["hors_sujet"]][::4] + [q for q in questions if q["hors_sujet"]][:2]

    dossier = ICI / "results" / datetime.now().strftime("%Y-%m-%d_%H%M")
    dossier.mkdir(parents=True, exist_ok=True)
    print(f"Resultats dans {dossier}")

    emb, llm = [], []
    if not args.sans_embedding:
        emb = bench_embeddings(verifier_modeles(MODELES_EMBEDDING, args.pull), questions)
        ecrire_csv(dossier / "embeddings.csv", emb)
    if not args.sans_llm:
        if args.sans_embedding:  # la partie B a besoin de l'index bge-m3
            ingest.indexer(DOCS, collection=nom_collection("bge-m3"), modele="bge-m3", afficher=False)
        llm = bench_llm(verifier_modeles(MODELES_LLM, args.pull), questions, dossier)
        ecrire_csv(dossier / "llm.csv", llm)

    rapport(dossier, questions, emb, llm)
    print(f"\nTermine : {dossier / 'rapport.md'}")
