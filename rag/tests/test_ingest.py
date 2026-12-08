# Tests de la lecture et du decoupage des documents (pas besoin du reseau)
from pathlib import Path

from ingest import decouper, lire_doc

DOCS = Path(__file__).resolve().parents[1] / "docs" / "sirt"


def test_lire_doc_extrait_l_en_tete():
    meta, texte = lire_doc(DOCS / "01_wifi_uha.md")
    assert meta["titre"] == "Se connecter au Wi-Fi de l'UHA"
    assert meta["source"].startswith("https://sirt.iutcolmar.uha.fr/")
    assert not texte.startswith("---")


def test_decouper_respecte_la_taille():
    texte = "\n\n".join(f"Paragraphe {i} " + "x" * 200 for i in range(20))
    morceaux = decouper(texte, taille=800, chevauchement=100)
    assert len(morceaux) > 1
    # un morceau = au plus taille + chevauchement + un paragraphe
    assert all(len(m) <= 800 + 100 + 220 for m in morceaux)


def test_decouper_garde_tout_le_texte():
    texte = "A\n\nB\n\nC"
    assert decouper(texte, taille=800) == ["A\n\nB\n\nC"]


def test_corpus_complet():
    fichiers = sorted(DOCS.glob("*.md"))
    assert len(fichiers) == 10
    for f in fichiers:
        meta, texte = lire_doc(f)
        assert meta.get("source") and len(texte) > 100


TOUS = Path(__file__).resolve().parents[1] / "docs"


def test_lecture_pdf_et_docx():
    from ingest import lister_docs
    fichiers = {f.name: f for f in lister_docs(TOUS)}
    meta, texte = lire_doc(fichiers["04_Connexion_Wifi_Eduroam_UHA.pdf"])
    assert "Wi-Fi" in meta["titre"] and "eduroam" in texte.lower()
    meta, texte = lire_doc(fichiers["02_Activation_Gestion_Compte_UHA.docx"])
    assert meta["titre"] == "Activation et Gestion du Compte Informatique UHA"
    assert "Université de Haute-Alsace (UHA)" not in texte   # bandeau retiré


def test_corpus_entier_et_morceaux_bornes():
    from ingest import lister_docs, origine
    fichiers = lister_docs(TOUS)
    assert len(fichiers) == 85
    assert sum(origine(f) == "site SIRT" for f in fichiers) == 10
    for f in fichiers:
        assert all(len(m) <= 1000 for m in decouper(lire_doc(f)[1]))


def test_ligne_sans_retour():
    texte = "abcdefghijklmnopqrstuvwxyz"
    morceaux = decouper(texte, taille=10, chevauchement=2)
    assert morceaux == [texte[:10], texte[8:18], texte[16:]]
