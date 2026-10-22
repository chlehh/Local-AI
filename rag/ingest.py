# Ingestion des documents dans ChromaDB
#
# Etapes : 1) lire les documents (.md, .pdf, .docx)
#          2) les couper en petits morceaux
#          3) transformer chaque morceau en vecteur avec Ollama (modele bge-m3)
#          4) ranger les morceaux et leurs vecteurs dans ChromaDB
#
# Lancement :
#   python ingest.py            -> tout le dossier docs/ (site SIRT + corpus de Yoann)
#   python ingest.py docs/sirt  -> seulement les 10 pages du site SIRT

import os
import sys
import time
from pathlib import Path

import requests

# Reglages (on peut les changer avec des variables d'environnement)
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
CHROMA_HOST = os.getenv("CHROMA_HOST", "localhost")
CHROMA_PORT = int(os.getenv("CHROMA_PORT", "8000"))
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")
COLLECTION = os.getenv("COLLECTION", "sirt")
TAILLE = 800        # taille max d'un morceau (en caracteres)
CHEVAUCHEMENT = 100  # on recopie la fin du morceau d'avant pour ne pas couper une idee en deux

# Bandeau repete en haut de chaque document de Yoann, on l'enleve car il ne sert a rien
BANDEAU = "Université de Haute-Alsace (UHA)"


# ---------- 1) Lecture des documents ----------

def lire_pdf(fichier):
    from pypdf import PdfReader
    pages = PdfReader(fichier).pages
    return "\n\n".join(page.extract_text() or "" for page in pages)


def lire_docx(fichier):
    import docx
    lignes = [p.text for p in docx.Document(fichier).paragraphs if p.text.strip()]
    return "\n\n".join(lignes)


def lire_md(fichier):
    """Lit un fichier Markdown. Nos pages du SIRT commencent par un en-tete :
    ---
    titre: ...
    source: https://...
    ---
    On recupere ces infos dans un dictionnaire."""
    texte = fichier.read_text(encoding="utf-8")
    infos = {}
    if texte.startswith("---"):
        entete, texte = texte[3:].split("---", 1)
        for ligne in entete.splitlines():
            if ":" in ligne:
                cle, valeur = ligne.split(":", 1)
                infos[cle.strip()] = valeur.strip().strip('"')
    return texte, infos


def lire_doc(fichier):
    """Renvoie (infos, texte) pour n'importe quel document."""
    infos = {}
    if fichier.suffix == ".pdf":
        texte = lire_pdf(fichier)
    elif fichier.suffix == ".docx":
        texte = lire_docx(fichier)
    else:
        texte, infos = lire_md(fichier)

    # on enleve le bandeau et les lignes vides du debut
    lignes = [x for x in texte.splitlines() if BANDEAU not in x]
    texte = "\n".join(lignes).strip()

    # titre : celui de l'en-tete, sinon la premiere ligne du document
    if "titre" not in infos:
        premiere_ligne = texte.splitlines()[0] if texte else fichier.stem
        infos["titre"] = premiere_ligne.lstrip("# ").strip()
    return infos, texte


def lister_docs(dossier):
    """Tous les documents du dossier, sous-dossiers compris."""
    fichiers = []
    for f in Path(dossier).rglob("*"):
        if f.suffix in (".md", ".pdf", ".docx"):
            fichiers.append(f)
    return sorted(fichiers)


def origine(fichier):
    """D'ou vient le document : du vrai site du SIRT ou du corpus genere de Yoann."""
    if fichier.parent.name == "sirt":
        return "site SIRT"
    return "corpus Yoann (document généré)"


# ---------- 2) Decoupage en morceaux ----------

def decouper(texte, taille=TAILLE, chevauchement=CHEVAUCHEMENT):
    """Garde les paragraphes ensemble quand ils tiennent dans un morceau."""
    if not 0 <= chevauchement < taille:
        raise ValueError("Le chevauchement doit être positif ou nul et inférieur à la taille")

    morceaux = []
    courant = ""
    for paragraphe in texte.split("\n\n"):
        paragraphe = paragraphe.strip()
        if not paragraphe:
            continue

        if courant and len(courant) + 2 + len(paragraphe) > taille:
            morceaux.append(courant)
            # On garde la fin du dernier morceau si on a assez de place.
            place = taille - len(paragraphe) - 2
            reprise = min(chevauchement, place)
            courant = courant[-reprise:] if reprise > 0 else ""

        if courant:
            courant += "\n\n"
        courant += paragraphe

        # Dans les PDF, on tombe parfois sur de tres longues lignes
        while len(courant) > taille:
            morceaux.append(courant[:taille])
            courant = courant[taille - chevauchement:]

    if courant:
        morceaux.append(courant)
    return morceaux


# ---------- 3) Vectorisation avec Ollama ----------

def vectoriser(textes, modele=EMBED_MODEL):
    """Envoie un texte (ou une liste de textes) a Ollama et recupere les vecteurs."""
    r = requests.post(f"{OLLAMA_URL}/api/embed", json={"model": modele, "input": textes}, timeout=600)
    r.raise_for_status()
    return r.json()["embeddings"]


# ---------- 4) Rangement dans ChromaDB ----------

def client_chroma():
    import chromadb
    return chromadb.HttpClient(host=CHROMA_HOST, port=CHROMA_PORT)


def indexer(dossier, collection=COLLECTION, modele=EMBED_MODEL, afficher=True):
    fichiers = lister_docs(dossier)
    if not fichiers:
        sys.exit(f"Aucun document trouve dans {dossier}")

    # on supprime l'ancienne collection pour repartir de zero
    client = client_chroma()
    try:
        client.delete_collection(collection)
    except Exception:
        pass  # elle n'existait pas encore
    col = client.create_collection(collection, metadata={"hnsw:space": "cosine"})  # distance cosinus

    debut = time.time()
    total = 0
    for f in fichiers:
        infos, texte = lire_doc(f)
        titre = infos["titre"]
        source = infos.get("source", f.name)  # l'URL du SIRT si on l'a, sinon le nom du fichier

        # on met le titre devant chaque morceau, ca aide beaucoup la recherche
        morceaux = [titre + "\n\n" + m for m in decouper(texte)]
        vecteurs = vectoriser(morceaux, modele)

        col.add(
            ids=[f"{f.stem}-{i}" for i in range(len(morceaux))],
            documents=morceaux,
            embeddings=vecteurs,
            metadatas=[{"titre": titre, "source": source, "fichier": f.name, "origine": origine(f)}
                       for _ in morceaux],
        )
        total += len(morceaux)
        if afficher:
            print(f"{f.name:60} {len(morceaux)} morceaux")

    duree = round(time.time() - debut, 1)
    if afficher:
        print(f"\nTotal : {len(fichiers)} documents, {total} morceaux, {duree} s (modele {modele})")
    return {"documents": len(fichiers), "morceaux": total, "duree_s": duree, "dimension": len(vecteurs[0])}


if __name__ == "__main__":
    dossier = sys.argv[1] if len(sys.argv) > 1 else "docs"
    indexer(dossier)
