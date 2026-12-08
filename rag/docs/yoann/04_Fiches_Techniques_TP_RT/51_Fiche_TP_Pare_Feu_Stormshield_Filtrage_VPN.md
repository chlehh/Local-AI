# Fiche Technique TP : Configuration d'un Pare-Feu Stormshield SNS (Filtrage, NAT, VPN)

**Catégorie :** Fiches Techniques & TP R&T  
**Référence :** Ressources : Parcours CYBER, R3.Cyber | Équipements : Boîtiers Stormshield SN210 / SN310 & VM EVA

---

## 1. Architecture de zones et politique de filtrage

Les pare-feux Stormshield Network Security (SNS) sont des boîtiers UTM/NGFW français qualifiés par l'ANSSI, utilisés dans les TP de sécurité périmétrique à l'IUT de Colmar.

La segmentation repose sur des interfaces dédiées à des niveaux de confiance distincts : `out` (WAN / Internet non fiable), `in` (LAN interne), `dmz1` (serveurs exposés web/mail) et `vlan`.

- Principe de sécurité par défaut : toute communication non explicitement autorisée est bloquée et journalisée (`Block all`).
- Règles de filtrage (Politique de sécurité > Filtrage et NAT) : création de règles explicites précisant la source, la destination, le protocole/port (ex. TCP 443 HTTPS), l'action (`Passer`), l'inspection applicative (IPS) et la journalisation.
- Translation d'adresses (NAT) : configuration du masquerading (SNAT dynamique) pour la sortie Internet du LAN, et de règles DNAT (redirection de ports) pour publier un serveur web hébergé en DMZ.

## 2. Mise en place d'un tunnel VPN IPsec site-à-site

Pour interconnecter de manière chiffrée deux sites distants (ex. Siège Colmar et Agence Mulhouse), on déploie un tunnel VPN IPsec en mode tunnel :

- Phase 1 (IKEv2) : authentification mutuelle par clé pré-partagée robuste (PSK) ou certificats X.509, chiffrement AES-256-GCM et intégrité SHA-384.
- Phase 2 (IPsec ESP) : définition des sous-réseaux locaux et distants à encapsuler (Traffic Selectors), activation du PFS (Perfect Forward Secrecy) et ajout des règles de filtrage autorisant les flux entre les réseaux distants.
