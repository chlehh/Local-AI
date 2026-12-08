# Guide Pratique Git et GitLab UHA pour les Projets SAÉ

**Catégorie :** Fiches Techniques & TP R&T  
**Référence :** Plateforme : https://gitlab.uha.fr | Ressources : R1.07, R2.07, Toutes SAÉ

---

## 1. Bonnes pratiques de gestion de versions en équipe

L'instance GitLab institutionnelle de l'Université de Haute-Alsace (https://gitlab.uha.fr) permet aux étudiants d'héberger leurs dépôts de code source, scripts d'automatisation et documentations techniques en Markdown pour l'ensemble des SAÉ.

- Création d'un dépôt privé par projet SAÉ et ajout des membres du groupe ainsi que des enseignants encadrants avec le rôle approprié (`Developer` ou `Maintainer`).
- Configuration d'une clé SSH personnelle sur son profil GitLab UHA afin de cloner et pousser du code sans ressaisir ses identifiants CAS.
- Rédaction systématique d'un fichier `.gitignore` excluant les fichiers temporaires, environnements virtuels Python (`venv/`), secrets et clés privées (`.env`, `*.pem`, `*.key`).

## 2. Stratégie de branches et fusion (Merge Requests)

Pour éviter les conflits lors du travail collaboratif à 3 ou 4 étudiants :

- Protéger la branche principale `main` contre les poussées directes (`git push --force` interdit).
- Créer une branche dédiée par fonctionnalité ou tâche (`git checkout -b feat/configuration-dns`) et publier des commits atomiques avec des messages explicites.
- Soumettre une `Merge Request` (MR) relue par un autre membre de l'équipe avant intégration dans `main`.
