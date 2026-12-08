# Fiche Technique TP : Soudure Fibre Optique et Mesures par Réflectométrie (OTDR)

**Catégorie :** Fiches Techniques & TP R&T  
**Référence :** Ressources : R1.04, R2.03, Parcours SÉCU-ROM | Salle TP Télécoms Bâtiment F

---

## 1. Préparation, clivage et épissurage par fusion

Dans le laboratoire télécommunications du département R&T, les étudiants réalisent le raccordement de fibres optiques monomodes (SMF G.652.D, cœur 9 µm / gaine 125 µm) déployées dans les réseaux opérateurs FTTH.

- Consigne impérative de sécurité : ne jamais regarder l'extrémité d'une fibre optique ou d'un équipement émetteur (laser infrarouge invisible dangereux pour la rétine) et déposer systématiquement les chutes de verre dans le conteneur à déchets dédié.
- Étapes de préparation : dénudage du revêtement primaire (250 µm) à la pince Miller, nettoyage minutieux à l'alcool isopropylique pur, puis coupe de précision à 90° à l'aide de la cliveuse optique.
- Fusion : alignement cœur-à-cœur dans la soudeuse à arc électrique, contrôle de l'atténuation estimée (doit être inférieure à 0,03 dB) et protection mécanique par manchon thermorétractable (smoove).

## 2. Caractérisation d'une liaison par réflectométrie optique (OTDR)

Le réflectomètre optique dans le domaine temporel (OTDR) permet d'analyser l'intégralité d'une liaison optique depuis une seule extrémité en mesurant la rétrodiffusion de Rayleigh et les réflexions de Fresnel aux longueurs d'onde normalisées 1310 nm et 1550 nm.

- Utilisation obligatoire d'une bobine amorce (100 à 500 mètres) en entrée de l'OTDR pour éliminer la zone morte d'atténuation et mesurer correctement le premier connecteur.
- Interprétation de la courbe : mesure de la longueur totale de la liaison, de l'atténuation linéique (en dB/km), des pertes d'insertion des connecteurs (pic de réflexion + chute) et des épissures (marche sans réflexion).
