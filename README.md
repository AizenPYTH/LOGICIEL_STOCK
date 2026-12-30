# Stock Mac — de la palette à l'annonce eBay

Logiciel Windows (`LogicielStock.exe`, dans sa propre fenêtre) pour l'atelier de
pièces détachées MacBook : réception des palettes, diagnostic, démontage,
étiquetage automatique sur la **DYMO LabelWriter 450 Twin Turbo**, rangement au
**téléphone Zebra**, et vente sur **eBay** en grande quantité.

Chaque pièce physique a son identifiant unique (`P-000245`) et garde toute son
histoire :

```
PALETTE        MACBOOK        PIÈCE            PRODUIT              ANNONCE eBay
LOT-001   →    MAC-045   →    P-000245    →    PR-00012        →    1 annonce, quantité 7
(fournisseur,  (diagnostic,   (QR collé,       (7 écrans A1466      (titre, photos, prix ;
 prix, docs)    configuration) bac, grade)      Argent grade A)      la quantité suit le stock)
```

Le but : **je valide une pièce, son QR code sort tout seul de la DYMO, je le colle
sur la pièce et je passe à la suivante.**

## Sommaire

1. [Comment ça marche](#comment-ça-marche)
2. [Installation sur le PC](#installation-sur-le-pc)
3. [Les sections du logiciel](#les-sections-du-logiciel)
4. [Nouveautés de la version 1.1](#nouveautés-de-la-version-11)
5. [Le parcours d'une palette, pas à pas](#le-parcours-dune-palette-pas-à-pas)
6. [Imprimante DYMO LabelWriter 450 Twin Turbo](#imprimante-dymo-labelwriter-450-twin-turbo)
7. [Téléphone Zebra](#téléphone-zebra)
8. [eBay : connexion, annonces en masse, ventes](#ebay--connexion-annonces-en-masse-ventes)
9. [Mode démonstration](#mode-démonstration)
10. [Procédure de test en 14 étapes](#procédure-de-test-en-14-étapes)
11. [Mise à jour du logiciel en un clic](#mise-à-jour-du-logiciel-en-un-clic)
12. [Mise à jour depuis la version 1.0 (ou 0.3)](#mise-à-jour-depuis-la-version-10-ou-03)
13. [Ce qui a été vérifié, ce qui reste à essayer chez vous](#ce-qui-a-été-vérifié-ce-qui-reste-à-essayer-chez-vous)
14. [Récupérer l'exe](#récupérer-lexe)
15. [Donner le logiciel à quelqu'un (sans eBay, imprimante ni Zebra)](#donner-le-logiciel-à-quelquun-sans-ebay-imprimante-ni-zebra)
16. [Un collègue sur le même compte eBay (son propre stock)](#un-collègue-sur-le-même-compte-ebay-son-propre-stock)
17. [Pour les développeurs](#pour-les-développeurs)

## Comment ça marche

```
 ┌───────────────────────────── PC Windows ──────────────────────────────┐
 │  LogicielStock.exe = base de données + écrans + file d'impression      │
 │  (sa propre fenêtre, comme EBAY MANAGER)            ⇄  eBay            │
 └───────┬──────────────────────────────┬────────────────────────────────┘
         │ Wi-Fi                         │ USB
 ┌───────┴─────────────────┐   ┌─────────┴───────────────────────┐
 │ Téléphone Zebra          │   │ DYMO LabelWriter 450 Twin Turbo │
 │ Chrome → page « Zebra »  │   │ rouleau gauche + rouleau droit  │
 └─────────────────────────┘   └─────────────────────────────────┘
```

Il n'y a **qu'un seul logiciel, sur le PC**. Le téléphone Zebra n'installe rien :
il ouvre la page Zebra du logiciel dans Chrome, par le Wi-Fi (même principe
qu'EBAY MANAGER, qui peut tourner en même temps). L'imprimante DYMO est pilotée
directement par le logiciel, **sans fenêtre d'impression**.

## Installation sur le PC

1. Téléchargez `LogicielStock.exe` (voir [Récupérer l'exe](#récupérer-lexe)) et
   placez-le dans un dossier à vous, par exemple `C:\LogicielStock\`.
2. Installez le **pilote DYMO** (voir [la section DYMO](#imprimante-dymo-labelwriter-450-twin-turbo)).
3. Double-cliquez sur l'exe : la fenêtre **Stock Mac** s'ouvre. Tant qu'elle est
   ouverte, le Zebra peut se connecter, les étiquettes s'impriment et les ventes
   eBay arrivent. La fermer arrête le logiciel (il demande confirmation).
   Relancer l'exe quand il est déjà ouvert ramène simplement sa fenêtre devant.
   La fenêtre utilise *Microsoft Edge WebView2*, déjà présent sur Windows 10 et 11.
4. La première fois, Windows demande d'autoriser l'accès au réseau : cochez
   **Réseaux privés**. Sinon le téléphone ne pourra pas se connecter (la commande
   de pare-feu à copier est dans Paramètres → Téléphone Zebra).
5. Les données sont dans le dossier `donnees` à côté de l'exe (base `stock.db`,
   documents des palettes, photos). Le logiciel fait **tout seul** une sauvegarde
   complète au démarrage puis toutes les 6 heures s'il y a eu du travail
   (**Paramètres → Sauvegardes & fiabilité**) ; indiquez-y un dossier sur une clé
   USB ou OneDrive pour en garder aussi une copie hors du PC.
6. Pour découvrir le logiciel sans rien toucher : double-cliquez sur
   **`Stock Mac DEMONSTRATION.bat`** (livré à côté de l'exe) — voir
   [Mode démonstration](#mode-démonstration).

Conseils : adresse IP fixe pour le PC (réservation dans la box), raccourci de
l'exe dans `shell:startup` pour un démarrage automatique.

## Les sections du logiciel

| Menu | À quoi il sert |
|---|---|
| **Aujourd'hui** | Ce qu'il y a à faire maintenant, dans l'ordre (ventes à expédier, étiquettes en erreur, Mac à diagnostiquer, à démonter, pièces à ranger, annonces à préparer) et les palettes en cours ; le reste (chiffres, dernières ventes, activité, QR du Zebra) est replié |
| **Palettes** | Toutes les palettes et leurs fournisseurs ; « Réceptionner une palette » (facture PDF, Excel, CSV ou liste collée) ; la fiche d'une palette montre son **parcours guidé** |
| **MacBook** | Tous les Mac ; la fiche d'un Mac montre son parcours (identifier → diagnostiquer → démonter → étiqueter → ranger) |
| **Diagnostic** | Les Mac à tester et le diagnostic point par point |
| **Démontage** | Démontage d'un Mac, ou de plusieurs Mac identiques en série (gabarits) |
| **Scanner / chercher** | La page « Recherche produit » : scannez une pièce avec le Zebra, sa fiche et sa traçabilité s'affichent sur le PC |
| **Pièces** | Les pièces à vendre regroupées en produits (une annonce par produit) ; « Plus » → pièces une par une, photos |
| **Rangement** | Bacs, emplacements, zones ; pièces à ranger |
| **Annonces eBay** | Préparer, relire, publier en masse ; annonces en ligne ; quantités |
| **Ventes** | Commandes à préparer, pièces réservées et leur emplacement, contrôle du colis au scan |
| **Rentabilité** | Ce que chaque palette a rapporté : achat, frais, ventes, frais eBay ; montants connus et estimés séparés |
| **Base Apple** | Modèles, années, couleurs, processeurs, RAM, SSD, cartes mères — modifiable sans code |
| **Paramètres** | Imprimante DYMO, file d'impression, Zebra, eBay, pièces et données, sauvegardes, historique |

Partout : la **recherche** en haut (n'importe quel code, n° de série, référence),
et une douchette USB branchée au PC ouvre directement la fiche scannée.

## Nouveautés de la version 1.1

### Atelier : diagnostic, démontage, rangement (décembre 2026)

- **Diagnostic par catégories** (écran, top case, batterie et alimentation, carte mère,
  connectivité, audio et refroidissement), 4 états par point (Fonctionnel / Défectueux
  / Non testé / Test impossible) et **alertes de contrôles complémentaires** — sans
  jamais noter un autre point défectueux d'office. Voir « 3. Diagnostic ».
- **Démontage simplifié** : récupération, état technique et grade esthétique A/B/C
  séparés ; HS = défectueux (plus un grade) ; plus de « Vendre / Garder » ; boutons
  **Retour / Annuler / Vérifier**, récapitulatif avec **Modifier**. Voir « 4. Démontage ».
- **Rangement** en deux scans (pièce ou produit, puis bac), enregistrement bloqué si
  un scan manque ou n'est pas valable. Voir « 8. Stock et rangement ».
- **Recherche d'un MacBook par modèle** dans les palettes.
- Une seule version du logiciel pour tout le monde (vous et votre collègue).
- Mise à jour de la base **sans perte** : l'ancien grade HS devient l'état
  « Défectueux », les grades A/B/C deviennent le grade esthétique, et deux points de
  diagnostic sont ajoutés (rétroéclairage, connecteur de charge). Copie de sécurité
  complète avant la mise à jour, comme toujours.

### Interface simplifiée (toutes les pages)

Chaque page montre d'abord l'essentiel et **une seule action principale** (le bouton bleu).
Le reste n'a pas disparu, il est rangé :

- **Sections repliables** (flèche ›) : historique, documents, détails techniques, photos,
  réglages avancés, suppression… Cliquez sur le titre pour ouvrir ; le logiciel se souvient
  de ce que vous laissez ouvert.
- **Menu « Plus »** (•••) en haut à droite d'une fiche : les actions secondaires
  (étiquette, identification, statut, supprimer…).
- **Parcours guidé** sur la fiche d'une palette : 1. Réceptionner · 2. Identifier les Mac ·
  3. Vérifier · 4. Diagnostiquer · 5. Démonter · 6. Étiqueter · 7. Ranger. Les étapes faites
  sont cochées, l'étape en cours est en bleu, et le bandeau **Prochaine étape** donne le bouton
  à cliquer (par exemple « Démonter MAC-908 » ou « Imprimer 22 étiquette(s) »).
  La fiche d'un Mac a le même parcours, en 5 étapes.
- **Aujourd'hui** remplace le tableau de bord : une liste « À faire maintenant », chaque ligne
  mène à la bonne page.

Noms du menu : *Tableau de bord* → **Aujourd'hui** ; *Fournisseurs et lots* et *Réception*
→ **Palettes** ; *Recherche produit* → **Scanner / chercher** ; *Produits récupérés* →
**Pièces** ; *Stock et rangement* → **Rangement**. Les raccourcis clavier ne changent pas.

Rien de ce qui marchait en 1.0 n'a été retiré ; vos données sont reprises telles
quelles (voir [Mise à jour](#mise-à-jour-depuis-la-version-10-ou-03)).

**Le plus simple : vendre les pièces d'un Mac en un clic**

Ouvrez le Mac (MacBook → cliquez sur son code) : la carte **« Vendre les pièces
de ce Mac »** est en haut.

1. Cochez ce que vous vendez (tout est coché par défaut, sauf les pièces de faible valeur).
   Un clavier, une batterie… restent dans leur top case, sauf si vous cochez **« vendre à part »**.
2. Ajustez le grade si besoin (le grade du Mac est proposé).
3. Cliquez **« Vendre la sélection »**. Les pièces sont créées, **toutes les
   étiquettes (nom + QR code) sortent d'un coup**, et les annonces arrivent en
   brouillon dans l'**atelier d'annonces**.
4. Dans l'atelier, vérifiez le prix et les photos, puis cliquez **« Publier la sélection »**.

Recliquer ne crée jamais de doublon et ne réimprime pas les étiquettes déjà sorties
(bouton « Réimprimer » plus bas sur la fiche du Mac).

**Grade de chaque Mac** : il est lu dans la liste du fournisseur (colonne « Grade » :
A, B, C, HS), il se corrige sur la fiche du Mac, et il est proposé pour ses pièces.
Pour une ligne de plusieurs Mac (« 15x A1707 »), la couleur et l'année ne sont jamais
choisies à votre place : « À préciser Mac par Mac ». Un modèle qui n'existe qu'en une
couleur (A1502 : Argent) est rempli tout seul.

**Identifier les Mac d'une palette** (palette → bouton « Identifier les Mac ») : une ligne par
Mac pour noter l'année, la couleur, le grade et le n° de série en regardant chaque Mac. En haut
de colonne, « Tous les Mac de la liste » remplit la colonne d'un coup ; corrigez ensuite les
exceptions. Un n° de série déjà pris ou une couleur qui n'existe pas pour le modèle est refusé.

**Démontage en série** : la case **« Grade de chaque Mac »** (cochée d'office) donne à chaque
Mac noté A, B ou C son propre grade pour ses pièces. Une pièce HS reste HS.

**Aller plus vite au clavier**

- **Actions** (en haut, ou **Ctrl + K**) : tapez quelques lettres (« photos manq »,
  « démont », un code `P-000245`, une référence `A1466`…) puis Entrée.
- Raccourcis : **g** puis une lettre (`g t` tableau de bord, `g r` réception,
  `g d` diagnostics, `g x` démontage, `g p` produits, `g s` stock, `g a` annonces,
  `g v` ventes, `g f` rentabilité, `g b` base Apple, `g o` paramètres…), **/** pour la
  recherche, **?** pour la liste complète.
- Les grands tableaux se **trient** d'un clic sur le titre d'une colonne (dates,
  montants, quantités triés comme des nombres).

**Démontage en série** — sur un Mac démonté, **Valider et appliquer à d'autres Mac**
ouvre un **écran de contrôle** : Mac concernés, exceptions dues à leur propre
diagnostic, pièces qui seront créées par type. **Rien n'est créé avant « Valider »**.
Les choix peuvent être gardés comme **gabarit**. **Modifier une pièce sur plusieurs
Mac** change en une fois ce que devient une pièce (ou son grade) sur des Mac déjà
démontés, sans jamais recréer de pièces.

**Atelier d'annonces** (Annonces eBay → **Atelier d'annonces**) — toutes les annonces préparées
sur une page, avec **modifications groupées** (prix fixé, en %, arrondi à ,90 ;
texte à remplacer ou à ajouter dans les titres ; catégorie, état, quantité maximale, régénérer depuis la
fiche), un **contrôle avant publication** (titres trop longs ou en double, prix
invalides, photo manquante, ORIGINAL sans preuve…) et l'**aperçu exact** de
l'annonce telle que l'acheteur la verra. Les **fiches commerciales** (une par type de
pièce) donnent le modèle du titre et de la description ; une ligne dont
l'information est inconnue est retirée, jamais devinée.

**Base de données Apple fiable** — chaque information (année, couleurs, processeurs,
RAM, SSD, écran…) a son **statut** : *vérifié* (source Apple ou constat sur un Mac,
avec la source notée), *possible* ou *inconnu*, plus la confiance, la date et qui
l'a saisi. Une barre « Fiabilité » montre ce qui reste à confirmer. Recherche
instantanée par nom (« pro 13 2017 »), identifiant (`MacBookPro14,1`) ou numéro de
carte mère (`820-…`) relevé sur la carte. Les **écarts** constatés sur vos Mac (RAM ou SSD absents de
la fiche) s'ajoutent en un clic, notés « possible ». Les références reçues sans
fiche sont listées avec **Créer la fiche** ; un modèle se **duplique**.

**Rentabilité des palettes** — par palette, par fournisseur, par modèle de Mac et
par mois. Chaque montant est soit **connu** (saisi, ou donné par eBay), soit
**estimé**, et c'est affiché. **Le prix d'achat n'est jamais réparti entre les
pièces** : la marge se calcule sur la palette entière (ventes − achat − frais du
lot − frais eBay − envois). Pour un résultat par modèle, vous choisissez la
méthode (aucune par défaut, part égale par Mac, au prorata de ce que rapporte
chaque Mac, ou prix saisi Mac par Mac). Frais de palette (transport, douane,
réparation…) sur la fiche du lot.

**Photos sans erreur de partage** — une photo n'est reprise automatiquement que
d'un produit **strictement identique** (type, modèle, couleur, grade, origine). Un
grade ou une couleur différents : interdit ; une information inconnue d'un côté :
« à confirmer ». Une pièce avec un défaut ne reçoit jamais la photo d'une autre.
**Photos manquantes** liste les produits sans photo et reprend en un clic les photos
identiques disponibles.

**Sauvegardes et fiabilité** (Paramètres → Sauvegardes & fiabilité) — sauvegarde
automatique (au démarrage puis toutes les 6 h, 30 gardées), copie dans un dossier de
votre choix, restauration contrôlée (l'état remplacé est lui-même sauvegardé),
vérification de la base, journal des erreurs, protection contre les doubles clics.

- **Sauvegarde OneDrive** : bouton « Activer la sauvegarde OneDrive » ; chaque sauvegarde et
  chaque photo sont alors copiées dans `OneDrive\Stock Mac - sauvegardes` (copie dans le cloud
  Microsoft, protège contre la panne ou le vol du PC). Les sauvegardes manuelles contiennent
  toutes les photos.
- **Mettre ce stock sur un autre PC** (même Wi-Fi, Stock Mac ouvert sur les deux) : sur ce PC,
  « Envoyer ce stock » affiche une adresse et un code à 6 chiffres (30 minutes) ; sur l'autre PC,
  « Recevoir le stock » avec cette adresse et ce code, puis « Restaurer cette sauvegarde ».
  Photos comprises. La connexion eBay se refait une fois sur l'autre PC (Paramètres → eBay →
  « Recevoir la connexion d'un collègue », avec le fichier `.stockmac`).

**Mode démonstration** — un stock fictif complet, à part de vos vraies données
(voir [Mode démonstration](#mode-démonstration)).

## Le parcours d'une palette, pas à pas

### 1. Réception

**Réception des palettes → Nouvelle palette.** Renseignez le fournisseur (créé
automatiquement la première fois), la date, le prix d'achat, et joignez la
facture ou le bon de livraison. Puis donnez la liste des Mac, au choix :

- **texte libre**, une ligne par référence : `15 × A1707 Silver`, `A1466 x 3`,
  `2 A1708 gris sidéral`, `Qté 4 A1466`, ou un numéro de série par ligne ;
- **fichier Excel (.xlsx) ou CSV** : les colonnes Référence / Couleur / Quantité /
  N° de série sont reconnues quel que soit leur nom (Model, Qty, Color, Serial…) ;
- **PDF** du fournisseur (facture avec du texte ; un PDF scanné en image ne peut
  pas être lu : saisissez la liste).

**Facture en tableau (ex. Foxway)** : cliquez sur la grande zone **« Facture ou
liste du fournisseur »** et choisissez le PDF — ou **glissez le PDF n'importe où
dans la fenêtre** — puis **« Analyser la liste »** (la lecture prend quelques
secondes : le bouton affiche « Lecture de la facture… »). Le fournisseur peut
rester vide : il est lu sur la facture. Une facture mise par erreur dans « Autres
documents » est lue aussi. Le logiciel lit le tableau même s'il fait plusieurs pages (une
ligne coupée par un saut de page est recollée) :

- le **modèle** est retrouvé d'après le nom : « MacBook Pro (13" 2016, 2 TBT3) » →
  A1708 2016, « MacBook Pro (15" 2017) » → A1707 2017, « Macbook Pro (13" 2020, M1) »
  → A2338… S'il reste un doute (« MacBook Pro (13" 2017) » sans le nombre de ports
  = A1706 ou A1708), la ligne est en erreur et vous choisissez ;
- la **couleur** (Space Gray → Gris sidéral, Silver → Argent, Gold → Or) ;
- le **grade fournisseur** : « Grade D », « Grade E », « No Power », « Working »…
  tel qu'écrit sur la facture. Il est affiché dans l'aperçu (colonne Grade), sur la
  fiche du Mac, dans la liste des Mac de la palette et au scan. Les Mac importés
  avant cette version le retrouvent d'après leurs notes ;
- le grade **A, B, C ou HS** (proposé pour les pièces au démontage) n'est rempli
  d'office que par un grade d'**aspect** (Appearance) ; sinon vous le choisissez
  (aperçu, ou palette → « Identifier les Mac ») ;
- la **mémoire**, le **SSD** (vide si « missing drive » / « Drive destroyed »), le
  **clavier** (SCA → QWERTY scandinave, INT → QWERTY international, USA, DEU…) ;
- le **prix d'achat de chaque Mac** = le prix de sa ligne (rien n'est réparti) ;
- dans les **notes du Mac** : tout ce que dit la facture (fonctionnement,
  processeur, disque, batterie, défauts).

Avant de créer les Mac, la carte **Facture** affiche le contrôle des montants
(« Articles 5 000,00 + frais 205,00 = 5 205,00 = total de la facture »). À la
création, la palette reçoit le n° de facture, le prix des Mac (s'il n'était pas
déjà saisi) et les **frais de port** de la facture (une seule fois, même si la
facture est importée deux fois) ; le PDF est rangé dans les documents de la
palette.

**Rien n'est créé tout de suite.** Le logiciel affiche une **vérification** ligne
par ligne, contrôlée avec la base Apple :

- référence inconnue (`A9999`) → erreur, à corriger ;
- **couleur qui n'existe pas pour ce modèle** (un A1466 « gris sidéral ») → erreur :
  seules les couleurs réelles du modèle sont proposées ;
- n° de série en double dans la liste ou déjà en stock → erreur ;
- modèle qui existe sur plusieurs années → avertissement « année à préciser au
  diagnostic » (ou choisissez l'année tout de suite) ;
- une seule couleur possible → remplie d'office (et indiqué).

Corrigez dans le tableau, puis **Valider** : les Mac `MAC-…` sont créés, leurs
étiquettes partent à l'imprimante. Tant qu'il reste une erreur, la validation est
refusée.

### 2. Base de données Apple

Les modèles, années, couleurs, processeurs, RAM / SSD possibles et cartes mères
viennent des pages d'identification officielles d'Apple. **Rien n'est inventé** :
une information qu'Apple ne publie pas (fréquence des puces M1/M2…) reste vide et
s'affiche « inconnu ». Vous pouvez ajouter ou corriger un modèle dans **Base de
données Apple** (vos modifications ne sont jamais écrasées par une mise à jour).

### 3. Diagnostic

**Diagnostics → choisir un Mac** (ou scanner son n° de série). Les points sont
**rangés par catégorie** :

| Catégorie | Points |
|---|---|
| Écran | Écran, Webcam |
| Top case | Clavier, Trackpad, Rétroéclairage du clavier, Touch Bar, Touch ID |
| Batterie et alimentation | Batterie, Connecteur de charge (MagSafe / USB-C) |
| Carte mère | Carte mère, Stockage |
| Connectivité | Wi-Fi / Bluetooth, Connecteurs internes / nappes, Ports |
| Audio et refroidissement | Haut-parleurs, Microphone, Ventilateur |

(Touch Bar, Touch ID… n'apparaissent que si le modèle en a.) Chaque point a **son
propre état** : **Fonctionnel / Défectueux / Non testé / Test impossible**, avec une
note et des photos si besoin. « Test impossible » sert quand on ne peut pas vérifier
(ex. Mac qui ne démarre pas) : la pièce reste à tester, elle n'est pas défectueuse.

**Alertes de contrôle** : dès qu'un point est noté défectueux, un encadré propose des
**vérifications complémentaires** (ex. écran défectueux → vérifier la nappe écran et
la carte mère ; batterie → vérifier le connecteur de charge). Ce ne sont que des
conseils : **aucun autre point n'est jamais noté défectueux automatiquement**.

Précisez aussi l'année, la couleur, le processeur, la RAM et le SSD : les listes
ne proposent que ce qui existe pour ce modèle. « Tout fonctionnel » remplit les
points pas encore notés. « Enregistrer et Mac suivant » enchaîne. **Le diagnostic
est repris au démontage** : l'état technique de chaque pièce est pré-rempli.

### 4. Démontage

**Démontage → choisir un Mac.** L'écran ne sert qu'au démontage : la liste des pièces
est celle **du modèle** (un A1466 n'a pas de Touch Bar), dans le **sens du démontage**
(du dessous du Mac vers le top case et l'écran). Pour chaque pièce, **trois réglages
séparés** :

| Réglage | Choix | À savoir |
|---|---|---|
| **Récupération** | Récupérée / Non récup. / Absente (et « Ensemble » pour une pièce d'un ensemble : clavier dans le top case…) | Récupérée = une pièce `P-…` est créée, étiquette imprimée. Ensemble = elle reste dans son ensemble et ne peut pas être vendue à part (pas de double vente) |
| **État technique** | Fonctionnel / Défectueux / Non testé / Test impossible | pré-rempli d'après le diagnostic |
| **Grade esthétique** | A / B / C | l'aspect seulement ; inutile pour une pièce absente ou non récupérée |

- **HS n'est pas un grade** : c'est l'état « Défectueux ». Une pièce **défectueuse peut
  être récupérée** : elle apparaît alors avec le badge **HS** (vendue « pour pièces »)
  et garde son grade esthétique.
- Une pièce **absente** n'a pas de grade.
- Les choix « Vendre » et « Garder » ont disparu de cet écran : une pièce récupérée
  part en stock, la mise en vente se fait ensuite dans Pièces / Annonces eBay. (Une
  pièce déjà gardée pour l'atelier le reste.)
- L'origine, la quantité et un défaut particulier sont dans le petit bouton de
  réglage au bout de la ligne ; « Autres pièces » affiche les pièces qu'on ne vend
  jamais seules.

**Corriger avant de valider** — en bas de l'écran :

| Bouton | Effet |
|---|---|
| **Retour** | revient à la fiche du Mac sans rien enregistrer |
| **Annuler** | efface les changements de la page |
| **Vérifier avant de valider** | affiche le **récapitulatif** (récupérées avec état et grade, absentes, laissées dans leur ensemble, non récupérables) et signale les pièces récupérées **non testées**. **Rien n'est encore enregistré.** |

Sur le récapitulatif : **Modifier** revient à la saisie (vos choix sont gardés),
**Annuler** abandonne sans rien enregistrer, **Valider le démontage** crée les pièces
(et « Valider et passer au suivant »). Le gabarit et « Valider et appliquer à d'autres
Mac » sont dans **Plus d'options**.

**Toutes les pièces sont « Original Apple » par défaut** (pièces démontées d'un
MacBook Apple : la preuve est écrite automatiquement, et « ORIGINAL » apparaît dans
les titres eBay). Le choix « Origine de toutes les pièces » en haut de la page les
change toutes d'un coup. Réglage : *Paramètres → Données → Grades et annonces*. Les
pièces déjà en stock passent en Original avec le bouton **« Passer toutes les pièces
en Original Apple »** (même page ; copie de sécurité faite avant ; les pièces
vendues, réservées ou dans une annonce eBay en ligne ne sont pas touchées).

**Emplacement dès le démontage** : quand il n'y a pas de doute (les pièces du même
produit sont déjà dans un bac, ou il n'existe qu'un bac pour ce type de pièce), la
pièce reçoit ce bac. En scannant son QR, la recherche produit affiche son **libellé**
et **où la ranger**. Sinon elle est « à ranger » et le bac proposé est indiqué. La
fiche du Mac liste chaque pièce avec son libellé et son emplacement, et le bouton
**« Imprimer toutes les étiquettes »**.

Pour chaque pièce, l'**origine** : Original Apple,
Compatible, Reconditionné, Origine inconnue (par défaut). « Original Apple »
**demande une preuve écrite** (Mac jamais ouvert, vis et étiquettes d'origine,
numéro Apple sur la pièce…) ; sans preuve, la mention est refusée. La preuve est
gardée sur la fiche avec le nom de l'opérateur et la date.

**Valider le démontage** : les pièces sont créées et **leurs étiquettes sortent aussitôt de
l'imprimante**, sans fenêtre. Relancer un démontage met les pièces à jour sans jamais les
dupliquer ; une pièce vendue ou réservée ne peut pas être retirée.

Astuce : **Plus d'options → Enregistrer comme gabarit** (sur le récapitulatif) garde vos
choix ; « Remplir avec le gabarit », en haut de l'écran de démontage, les réapplique
d'un clic au Mac suivant du même modèle.

### 5. Démontage en masse (« Appliquer à 19 autres Mac »)

Sur le récapitulatif du démontage d'un Mac, **Plus d'options → Valider et appliquer à d'autres Mac** propose les Mac
pas encore démontés : **même modèle**, **même configuration exacte**, ou **même
palette**, puis vous cochez ceux à traiter. Pour chacun :

- la décision du Mac modèle est appliquée **en respectant son propre diagnostic** :
  une pièce défectueuse ou absente sur ce Mac n'est **jamais** sélectionnée, et
  apparaît dans la liste des **exceptions** ;
- une pièce qui n'existe pas sur ce modèle est ignorée ;
- « Original Apple » n'est recopié que si vous cochez avoir vérifié chaque Mac et
  donnez la preuve ; sinon l'origine reste « inconnue ».

Le résultat liste les pièces créées et les exceptions par Mac ; ouvrez ensuite
n'importe quel Mac pour retoucher son démontage.

### 6. Produits récupérés et regroupement

Les pièces **commercialement identiques** sont regroupées automatiquement en un
**produit** `PR-…` : même type de pièce, même référence de Mac, même couleur
(quand elle compte), même configuration (carte mère), même grade, même origine.
Exemple : `PR-00012` = « Écran complet — MacBook Air 13.3" A1466 · Argent —
Grade A », 7 pièces disponibles.

- Chaque pièce physique **garde son QR code, son Mac d'origine et son historique**.
- Une pièce avec un **défaut particulier** (rayure…) forme son propre produit,
  avec ses photos : elle n'est jamais vendue comme ses jumelles parfaites.
- Changer le grade ou l'origine d'une pièce la fait changer de produit.
- Une pièce dont on ne connaît pas encore la référence du Mac ou le grade
  (pièces reprises de la version 0.3) reste **« à compléter »** et n'est mélangée
  à aucune autre.

Dans la base, pièce, groupe, produit et annonce sont distincts : une annonce
eBay vend un produit, avec une quantité égale aux pièces disponibles.

### 7. Photos

- **Une photo pour tout le produit** : sur la page d'annonce du produit, ou les
  photos d'une pièce avec **Pour tout le produit** (fiche du produit). Elle sert à l'annonce.
- **Photos individuelles** pour une pièce avec un défaut.
- **Photothèque** : photos par type de pièce, modèle, couleur et grade,
  réutilisées automatiquement pour les nouveaux produits identiques.
- Depuis le Zebra : scanner la pièce → **Photos** (appareil photo du téléphone).

La description eBay indique honnêtement l'origine des photos (photo de la pièce
vendue, ou photo d'une pièce identique).

**Envoi des photos chez eBay** : le logiciel utilise la **Media API** d'eBay
(l'ancienne méthode « UploadSiteHostedPictures » a été arrêtée par eBay le
30 septembre 2026 et répondait « eBay (404) : envoi de la photo refusé »).
Avant l'envoi, une photo trop grande est réduite à 1600 px, une photo de
téléphone est redressée et un PNG est converti en JPEG ; une photo déjà
correcte part telle quelle. Si eBay répond « reconnectez le compte eBay »,
refaites **Paramètres → eBay → Se connecter**.

**Mauvaise photo (capture d'écran)** : une image très allongée en hauteur (rapport
largeur/hauteur au-delà de 1:1,9, comme une capture d'écran d'iPhone ou d'Android) est
signalée dès l'envoi, marquée « Capture d'écran ? » sur la fiche du produit, sur la page
de l'annonce (qui montre exactement les photos envoyées à eBay) et dans la revue avant
publication. Rien n'est bloqué : si ce n'est pas la bonne, supprimez-la (corbeille),
ajoutez la vraie photo puis **Mettre à jour sur eBay**. Dans la galerie du téléphone,
les captures d'écran sont mélangées aux photos : vérifiez la miniature avant d'envoyer.

### 8. Stock et rangement

**Rangement** (menu de gauche) est l'étape de la personne qui range, en trois gestes :

1. **Scanner la pièce** (`P-…`) **ou le produit** (`PR-…` : toutes ses pièces en stock
   sont rangées ensemble). La ligne verte confirme ce qui a été lu et où c'est rangé
   aujourd'hui.
2. **Scanner le bac de destination** (`BAC-…`). La ligne verte donne son emplacement.
3. **Enregistrer l'emplacement.**

Le bouton reste **bloqué** tant qu'un des deux scans manque ou n'est pas valable :
code inconnu, un bac scanné à la place de la pièce (ou l'inverse), pièce vendue ou
restée dans son ensemble, bac réservé à un autre type de pièce. Au Zebra ou à la
douchette, le « Entrée » final vérifie le scan ; il n'enregistre rien tout seul. Sur
un téléphone ordinaire, le bouton appareil photo à droite de chaque champ lit
l'étiquette sur une photo. Les derniers rangements sont listés dessous.

**Bacs et pièces à ranger** (en haut de la page) : créez les bacs (`BAC-ECR-01`…) avec
leur emplacement et leur zone, et voyez les pièces encore sans bac. Au Zebra, les modes
**Ranger** (le bac, puis les pièces) et **Déplacer** (un bac déplacé emmène toutes ses
pièces) restent disponibles.

### Retrouver un MacBook dans les palettes

En haut de **Palettes** (et de la fiche d'une palette), le champ **« Chercher un
MacBook »** trouve un Mac par **modèle** : « Pro 13 », « Air », `A1706`, l'année, la
couleur (« gris sidéral »), le grade, ou une partie du n° de série. Tous les mots
doivent correspondre. Les Mac trouvés s'affichent avec leur palette et leur étape :
cliquez sur la ligne (ou « Ouvrir la fiche ») pour ouvrir la fiche du bon Mac.

## Imprimante DYMO LabelWriter 450 Twin Turbo

### Installation

1. Installez le **pilote officiel DYMO pour Windows** : *DYMO Connect for Desktop*
   ou *DYMO Label Software 8.7*, depuis le site de DYMO. Les deux installent le
   pilote de la 450 Twin Turbo.
2. Branchez la DYMO en **USB** et allumez-la. Dans Windows → *Imprimantes et
   scanners*, elle apparaît sous le nom « DYMO LabelWriter 450 Twin Turbo ».
3. Chargez le rouleau d'étiquettes **DYMO 11353 / S0722530** (13 × 25 mm, deux
   étiquettes côte à côte) **à gauche**.

### Étiquettes 11353 : deux par rangée, rouleau gauche uniquement

- Le logiciel imprime **uniquement sur le rouleau gauche**. Il ne passe **jamais**
  tout seul sur le rouleau droit, même s'il n'y a plus d'étiquettes à gauche. Si le
  pilote ne trouve pas le rouleau gauche, rien n'est imprimé et la file attend
  (message dans Paramètres → File d'impression). La source « automatique » du
  pilote (qui change de rouleau) n'est jamais utilisée.
- Une rangée = **deux étiquettes indépendantes** : chacune a **son propre QR code**,
  donc sa propre pièce. Le même identifiant n'est jamais imprimé deux fois sur une rangée.
- La file remplit les rangées **deux par deux**, dans l'ordre. Si le nombre est
  impair, la dernière place reste **blanche** : aucun faux identifiant n'est inventé.
- Sur chaque étiquette : un grand QR (≈ 11 mm, facile à lire au Zebra),
  l'identifiant en clair (`P-000245`), puis le **nom de la pièce** (Ventilateur,
  Trackpad…), la référence et le grade, et le Mac d'origine. Sur les 7 étiquettes
  d'un Mac, vous savez donc laquelle va sur quelle pièce.
- Réglages (Paramètres → Rouleaux) : bouton **« Régler pour DYMO 11353 »**,
  dimensions, espace entre les deux étiquettes, **décalage en mm** pour
  l'étalonnage. Le format « 11353 » du pilote est choisi tout seul s'il existe.
- **Test** : « Enregistrer et imprimer un test » sort **une rangée avec deux QR
  différents** (les deux dernières pièces créées, sinon TEST-A / TEST-B). Scannez
  chacune avec le Zebra (Recherche produit) : chacune doit ouvrir **sa** fiche.

> Ce format a été vérifié par des tests automatiques (dimensions au pixel près, chaque QR décodé
> et relié à la bonne pièce, aucune impression sur le droit). **Il n'a pas encore été vérifié sur
> la vraie DYMO 450 Twin Turbo avec un rouleau 11353** : faites le test ci-dessus et corrigez le
> décalage si l'impression est décalée. Le réglage « Les deux rouleaux » de la version 1.0 reste disponible.

Le logiciel n'utilise **pas** les SDK récents de DYMO (DYMO Connect SDK, Web
Service), surtout faits pour les LabelWriter 550. Il imprime par **le pilote
Windows de la 450 Twin Turbo**, comme DYMO Label Software : c'est ce pilote qui
choisit le rouleau gauche ou droit et le format d'étiquette.

### Réglages (Paramètres → Imprimante d'étiquettes)

- **Mode** : DYMO LabelWriter (par défaut).
- **Imprimante** : la DYMO trouvée sur le PC (la 450 Twin Turbo est choisie
  d'office si elle est branchée). L'état s'affiche : prête, débranchée, hors
  ligne, plus d'étiquettes, en pause…
- **Rouleau des pièces** : gauche ou droit. L'autre rouleau reçoit les étiquettes
  de bacs, de Mac et de palettes.
- Pour **chaque rouleau** : le **format** connu du pilote (ex. 11354
  Multi-Purpose 57 × 32 mm, 99012…), le type de code (**QR code**, **code-barres**
  Code 128, ou **les deux**), le nom de la pièce sous le code ou non. Le dessin est
  fait à la taille exacte de l'étiquette annoncée par le pilote ; l'aperçu à
  l'écran est le même dessin.
- **Imprimer automatiquement à la validation** (activé) : pièces créées au
  démontage, Mac créés à la réception. Option : aussi les pièces restées dans un
  ensemble.
- **Enregistrer et imprimer un test** sur chaque rouleau.

### Ce que contient l'étiquette

Le QR code (ou le code-barres) contient **seulement l'identifiant** (`P-000245`) :
n'importe quel lecteur le lit, et toute la fiche s'affiche au scan sur le Zebra.
Sous le code : l'identifiant en clair et, si vous le voulez, le nom court de la
pièce.

### La file d'impression (Paramètres → File d'impression)

Chaque étiquette passe par une file : *en attente → envoyée → imprimée*.

- **Avant chaque envoi**, le logiciel vérifie que la DYMO est branchée et prête.
  Si elle est débranchée, hors ligne ou vide, **rien n'est envoyé** : les
  étiquettes attendent et partent toutes seules quand elle revient. Rien n'est perdu.
- **Pas de doublon** : une pièce déjà imprimée n'est pas réimprimée par une
  nouvelle validation ; un double clic ne crée pas deux étiquettes.
- Après 3 échecs, l'étiquette passe **en erreur** avec le message du pilote :
  **Relancer** (une ou toutes), **Annuler**, ou **Réimprimer** une étiquette déjà
  sortie depuis la fiche d'une pièce (ou au Zebra).
- Si la DYMO est débranchée pendant une impression, le travail bloqué dans
  Windows est retiré et les étiquettes non sorties repassent en attente.

Autres imprimantes possibles (même page) : Zebra en réseau (ZPL, port 9100), Zebra
en USB (pilote ZDesigner), ou la fenêtre d'impression du navigateur (secours).

**LabelWriter 550** (ou 450 / 450 Turbo, un seul rouleau) : installez DYMO Connect for
Desktop, branchez-la en USB, c'est tout. Elle est trouvée automatiquement et imprime
directement, sans rouleau à choisir. Mêmes étiquettes 11353 / S0722530 (13 × 25 mm,
deux côte à côte = 26 × 25 mm), même rendu que sur la Twin Turbo : grand QR (≥ 10 mm),
identifiant en gras dessous, nom de la pièce (abrégé s'il ne tient pas : « Conn.
charge »), puis la référence et le grade s'il reste la place. Aucun texte sous 2 mm ;
le reste se retrouve en scannant le QR. Les deux étiquettes d'une rangée portent
toujours deux identifiants différents. Si l'étiquette sort décalée ou à la mauvaise
taille : Paramètres → Imprimante → format « 11353 » et décalage. Essai sur une vraie 550
encore à faire.

**MakeID Label Printer D50** (bande continue, cartouches ZD26-8 de 26 mm ou ZD50-8 de
50 mm) : installez le pilote Windows MakeID (makeid.com, rubrique support), branchez-la
en USB. Elle est trouvée automatiquement (une DYMO branchée reste prioritaire). Dans
Paramètres → Imprimante, choisissez la **cartouche** (26 ou 50 mm) : l'aperçu s'affiche
à côté. Une étiquette par pièce, envoyée seule à Windows, avec une longueur calculée
d'après le contenu (environ 5 cm en 26 mm, 7 à 9 cm en 50 mm) :
- 26 mm : QR + identifiant + nom abrégé ;
- 50 mm : QR + identifiant + nom + modèle du Mac + grade (s'il y a la place).
Aucun format DYMO (11353, 50 × 20 mm) n'est imposé. La D50 coupe à la fin de chaque
impression ; si les étiquettes sortent collées, activez la coupe automatique dans les
Options d'impression du pilote MakeID. Si le pilote refuse la longueur sur mesure,
l'étiquette est posée au début de sa page. Pas encore essayé sur une vraie D50 ; si
seul MakeID Connect est installé (pas d'imprimante dans Windows), l'aperçu PNG de
Paramètres peut y être ouvert et imprimé.

**PC sans DYMO** (n'importe quelle imprimante, même une grande imprimante de bureau) :
rien à régler. Quand aucune DYMO n'est installée dans Windows, « Imprimer » ouvre la
fenêtre d'impression de Windows avec les étiquettes sur une **feuille A4** à découper ;
les imprimantes détectées sont listées dans Paramètres → Imprimante. « Imprimer une
étiquette de test » sort deux QR (TEST-A et TEST-B) : scannés avec le téléphone, ils
affichent « Étiquette de test bien lue ». Dès qu'une DYMO est installée, elle reprend
la main automatiquement.

## Téléphone Zebra

Tout est rappelé dans **Paramètres → Téléphone** (QR code de l'adresse,
état de la connexion, commande du pare-feu).

### Sans Zebra : un téléphone ordinaire (iPhone ou Android)

Rien à installer, aucun réglage : le téléphone sert de scanner avec son appareil photo.
Le Zebra et un téléphone ordinaire peuvent servir en même temps.

1. Le téléphone est sur le **même Wi-Fi** que le PC.
2. Ouvrez l'**appareil photo** du téléphone, visez le QR code de **Paramètres → Téléphone**
   et touchez le lien : la page **Scanner** s'ouvre (la même que sur le Zebra).
3. Gardez-la sur l'écran d'accueil : iPhone (Safari) **Partager → Sur l'écran d'accueil** ;
   Android (Chrome) **⋮ → Ajouter à l'écran d'accueil**.
4. Pour scanner : bouton **Scanner avec l'appareil photo**, photographiez l'étiquette à
   10–15 cm, bien nette. Le PC lit le QR code (ou le code-barres) et la fiche s'affiche ;
   les modes Rechercher, Ranger, Déplacer, Commande et Sortie marchent comme au Zebra.
   S'il y a deux étiquettes sur la photo, le téléphone demande laquelle.

C'est une photo par scan (le Zebra reste plus rapide pour ranger 50 pièces d'affilée).
La vidéo en continu n'est pas possible ici : les navigateurs ne donnent l'accès à la caméra
en direct qu'aux sites en HTTPS, alors que la photo marche sur le Wi-Fi local sans rien régler.

### Le Zebra (DataWedge)

1. Connectez le Zebra au **même Wi-Fi** que le PC.
2. Scannez le QR code du tableau de bord, ou ouvrez Chrome à l'adresse indiquée
   (par exemple `http://192.168.1.20:8765/scan`). Menu ⋮ → « Ajouter à l'écran
   d'accueil ». La pastille **« Connecté au PC »** confirme la liaison.
3. **DataWedge** : si le profil d'EBAY MANAGER existe déjà (associé à Chrome), il
   marche tel quel. Sinon : nouveau profil `Stock` ; application associée
   `com.android.chrome` (activité `*`) ; décodeurs **QR Code** et **Code 128**
   activés ; **sortie clavier** activée avec **Envoyer la touche ENTRÉE** ;
   sortie Intent désactivée.

### Recherche produit (sur le PC)

Menu **Stock → Scanner / chercher** (page « Recherche produit ») : scannez une étiquette avec le Zebra (page
scanner ouverte sur le téléphone) et la fiche de la pièce **s'affiche aussitôt sur
le PC** : nom, libellé, grade, bac, photos, annonce, Mac d'origine, avec « Ouvrir la fiche »
et « Réimprimer l'étiquette ». La partie **Traçabilité — facture d'achat** donne le
fournisseur, le n° et la date de la facture, la palette et sa date de réception, la
ligne de la facture, le grade fournisseur, le prix payé pour le Mac et le lien vers
le PDF de la facture. La douchette USB et la saisie au clavier marchent
aussi. La page scanner du téléphone ouverte par erreur sur le PC a un bouton
**« Retour au logiciel »**.

### Numéros Apple 661-… (référence de pièce)

Un numéro Apple de pièce (ex. `661-05095`, écran) tapé ou scanné n'importe où
(recherche, scan, réception, fiche du Mac, pièce seule) est **reconnu et converti en
référence A…** : `661-05095` → écran de MacBook **A1706 ou A1708**. La recherche
propose alors les MacBook et les écrans en stock de ces références. Quand un numéro
couvre plusieurs références, le logiciel le dit et demande la référence gravée sous le
Mac au lieu de choisir au hasard. Le numéro 661 n'est **jamais** imprimé sur les
étiquettes ni mis dans les annonces. La liste (46 numéros, d'après la fiche
« MacBook Display Match » et des sources publiques) est dans
`stock/data/references_661.json` ; un numéro inconnu est signalé « à compléter ».

### Ajouter une pièce seule (sans palette ni facture)

**Pièces → Ajouter une pièce seule** (aussi dans Palettes et dans le menu des
Pièces à vendre) : type de pièce, référence du Mac **ou numéro 661-…**, couleur,
quantité (pièces identiques, 20 au plus), état technique, grade A/B/C, origine
(« Original Apple » demande une preuve), provenance (Leboncoin, particulier…),
date, prix payé (facultatif, gardé tel quel, jamais réparti) et note. La pièce
rejoint le stock comme les autres : produit, étiquette, rangement, annonce eBay,
traçabilité. L'achat apparaît dans **Palettes → Achats à l'unité** ; il n'est compté
ni comme une palette de Mac ni comme un MacBook.

### Nouveautés de l'atelier (recherche, diagnostic, bacs, palettes de pièces)

- **Sécurité du Wi‑Fi** : le téléphone (et tout appareil du réseau) scanne, prend des photos et consulte le
  stock, mais les **clés et la connexion eBay, les sauvegardes et la mise à jour** ne s'ouvrent que sur le PC.
- **Sans internet** : une photo de la bibliothèque pas encore téléchargée affiche une vignette grise,
  sans faire attendre le logiciel ; elle se télécharge au retour d'internet.
- **Annonce tombée à 0 pièce** : si eBay refuse la quantité 0, l'annonce est terminée automatiquement
  (elle ne reste pas en ligne pour une pièce qui n'existe plus).

- **Page MacBook** : les résultats s'affichent pendant la frappe (tapez `A1706`, inutile
  d'appuyer sur Entrée). La recherche couvre la référence, le code, le n° de série, le modèle et la couleur.
- **Diagnostic** : après « Enregistrer et Mac suivant », le bouton **Mac précédent** ramène au
  Mac que vous venez de faire. Le **grade A / B / C / HS** se choisit en bas, à côté des boutons
  d'enregistrement (tous les boutons d'enregistrement sont bleus).
- **Revenir en arrière à tout moment** (diagnostic, démontage, pièces prêtes) :
  - *Fiche du Mac → Revoir le diagnostic* : un point corrigé après le démontage met à jour les
    pièces déjà sorties (OK → défectueux = HS, et l'inverse). Le message indique les pièces modifiées.
  - *Fiche du Mac → Revoir le démontage* : la récupération, l'état et le grade de chaque pièce restent modifiables.
  - *Fiche pièce → Fonctionnement, grade…* : Fonctionnel / Défectueux (HS) / Non testé, et le grade A / B / C.
  - *Page produit* : chaque pièce a sa petite correction (fonctionnement + grade + ✓). La pièce change
    de produit si besoin ; les pièces vendues ou réservées ne bougent pas.
- **Bacs avec capacité** : *Rangement → Créer des bacs* (type de pièce, emplacement, nombre,
  **capacité**). Un bac plein n'est plus proposé et le rangement y est refusé ; la capacité se
  change sur la page du bac. En préparant une annonce, le logiciel indique où ranger chaque pièce :
  « Rangez P-000123 dans BAC-ECR-01, Étagère A2 — ce sera la dernière place ».
- **Palettes de pièces ou de téléphones** : à la réception, choisissez *La palette contient : des
  pièces ou des téléphones*, puis saisissez une ligne par type (écran A1706 Gris sidéral × 12, top
  case A2338 × 4, iPhone 13 × 5…). Nouveau type de pièce **Téléphone**. Le prix d'achat reste celui
  de la palette (jamais réparti). Depuis une palette existante : menu *Ajouter des pièces ou téléphones*.
- **eBay** : l'état est adapté aux états autorisés par la catégorie (ex. claviers, cartes mères :
  « Occasion » 3000 au lieu de « très bon état » 4000) ; la description boutique complète part dans
  l'annonce, la fiche article reçoit un texte court (limite eBay de 4000 caractères).

### Contrôle des écrans et top cases à la chaîne

Pour une palette d'écrans (ou de top cases) reçus seuls, sans facture :

1. **Palettes → Nouvelle réception → « Des pièces ou des téléphones »** : une ligne par modèle et couleur
   (ex. écran A1706 Gris sidéral × 12). Les étiquettes s'impriment, collez-en une sur chaque écran.
   Vous pouvez aussi coller la liste (« 9 x A1932 gris », « 4 x 661-10357 argent », « 3 top case A2338 »,
   « 5 x iPhone 13 ») ou déposer le fichier : elle remplit ce tableau, sans demander d'année ni de ports
   (un écran convient à toutes les années de sa référence). Vérifiez, puis « Ajouter à la palette » (en bas du tableau).
   Le grade est **« À tester »** et l'état **« Non testé »** par défaut : un écran sans grade n'a pas encore
   d'annonce possible. C'est la page Contrôle qui lui donne son vrai grade.
2. **Atelier → Contrôle** (ou « Contrôler les écrans » sur la fiche de la palette) : le logiciel propose
   l'écran suivant ; vous pouvez aussi scanner son étiquette.
3. Branchez l'écran sur le testeur, fond blanc, puis :
   - **Fonctionne** : oui, ou **Non — HS** (touche H) ;
   - **Grade** A, B ou C (touches A, B, C) ;
   - **Défauts** en un clic : petite tache jaunâtre, grande tache, pixel mort, rayures sur la dalle,
     coque abîmée, charnière… ou **Parfait** (touche P). Un champ « Autre défaut » pour le reste ;
   - **Photos de l'écran, tout d'un coup** (vue d'ensemble allumé, dos, charnières, gros plan de chaque défaut),
     depuis le PC ou avec le téléphone (scannez l'étiquette, « Photo ») :
     elle apparaît sur la page du PC en quelques secondes.
4. **Entrée** (ou « Enregistrer et suivant ») : l'écran suivant s'affiche. « Précédent » revient sur le dernier.

Ce qui en sort, tout seul, dans **Annonces eBay** :
- les écrans **parfaits** de même modèle, couleur et grade forment **une seule annonce avec une quantité** ;
- un écran **avec défaut** a **son annonce à lui**, avec ses photos, le défaut écrit dans la description
  (« Défaut constaté : petite tache jaunâtre visible sur fond blanc. Voir photos. ») et, quand il reste
  de la place dans les 80 caractères, dans le titre ;
- un écran **HS** part en « pour pièces ».
- un écran ou un top case **pas encore contrôlé** ne peut pas être mis en annonce (le contrôle avant
  publication l'indique ; une annonce déjà en ligne n'est pas bloquée) ;
- le titre donne **toutes les années** de la référence (« A1932 2018 2019 ») et la description les autres
  MacBook qui prennent le même écran d'après les numéros 661 (« … et MacBook Air 13,3" A2179 (2020) »).
  Si le titre dépasse 80 caractères, les années sont retirées avant le grade.

**Bac dès la réception** : sur la page des pièces de la palette, la colonne « Bac » (ex. R-05, un nouveau nom
crée le bac) range et numérote tout de suite les pièces de la ligne (R-05 1, R-05 2…) ; les étiquettes sortent
une seule fois, avec le numéro. Le Contrôle les montre déjà dans leur bac.

**Bacs numérotés (une annonce par écran)** : un bac et un carton, c'est la même chose, il n'y a que des bacs.
Tapez le bac en haut de la page Contrôle (ex. « R-01 » ; un nouveau nom crée le bac). Un écran déjà rangé
dans un bac (page Bacs → « Ranger les pièces cochées dans ») apparaît directement dans ce bac au Contrôle.
Chaque écran contrôlé reçoit le numéro suivant (R-01 1, R-01 2…) : écrivez-le sur son sachet. Il a alors
**sa propre annonce**, même s'il est parfait, avec le SKU « R-01 17 », le même titre que ses semblables et
**ses propres photos**. À la vente, le logiciel indique « à prendre dans R-01, sachet n° 17 ». Un écran déjà
numéroté garde son numéro si on le corrige ; un numéro n'est jamais réutilisé. Bac vide = pas de numéro
(les écrans parfaits identiques sont alors regroupés en une annonce avec une quantité).

**Numéroter et étiqueter avant le test** : sur la page Contrôle, « Numéroter les [21] premiers dans le bac
[R-01] », puis le reste dans R-02 ; ensuite « Imprimer les N étiquettes » : chaque étiquette porte en gros
« R-01 1 », le QR et le modèle. Le contrôle garde ce numéro.

**Photo à l'envers** : bouton ↻ en haut à gauche de la photo (page Contrôle, fiche de la pièce, produit…) :
un quart de tour vers la droite à chaque clic, sans perdre ce qui est coché. Fiche d'un écran : « ← Précédent »
et « Suivant → » (ou les flèches du clavier) passent aux autres écrans de la palette, dans l'ordre de la page Contrôle.

La liste « À contrôler » est rangée par modèle puis couleur : les A1932 gris à la suite, puis les A1932 argent…

Se tromper n'est pas grave : rescannez l'étiquette sur la page Contrôle, corrigez, enregistrez.
Le prix d'achat de la palette n'est jamais réparti entre les écrans.

### Bibliothèque (photos de référence des pièces)

**Menu de gauche → Bibliothèque.** La liste des modèles s'affiche : **40 MacBook**
(A1181 à A3114) et **les iPhone** (du premier iPhone à l'iPhone 17). Cliquez sur un modèle
(ex. A1706) : **tous ses composants apparaissent avec leur photo**, rangés par type (écran
complet, dalle, top case, clavier, trackpad, batterie, ventilateur, haut-parleurs, nappes,
carte mère, connecteur de charge…). Une case de recherche filtre les modèles.

- **Rien à importer** : le catalogue (environ 1 750 pièces) est fourni avec le logiciel. Chaque
  photo se télécharge toute seule la première fois qu'elle s'affiche, puis reste sur le PC
  (dossier des photos, sous-dossier `bibliotheque`). **Tout télécharger maintenant** les
  récupère toutes d'un coup pour travailler hors ligne (environ 90 Mo). Rien n'est supprimé.
- **Sources** : MacBook — boutique **Meifixes** (écrans complets, dalles, top cases, claviers,
  petites pièces) ; iPhone — pages « Parts » d'**iFixit**. Une pièce n'est rattachée qu'aux
  modèles que la source indique elle-même.
- **Vos photos d'abord** : sur la page d'un modèle, vos photos de la photothèque (écran, top
  case…) passent en tête, encadrées en vert.
- **Où elles apparaissent** : sur la fiche de la pièce (« Photo de référence ») et, en petit,
  à côté de chaque pièce sur la page de **démontage**.
- **Compatibilité vérifiée seulement** : une photo n'est montrée que pour les références de
  MacBook écrites par la source dans le nom de la pièce, et pour les années qu'elle indique
  (ex. haut-parleur A1278 « Mid 2009 – Mid 2010 » ≠ « 2011 – 2012 »). Si l'année du Mac est
  inconnue et que la source en précise une, rien n'est montré plutôt qu'une photo douteuse.
- **Vos photos d'abord** : pour l'écran complet et le top case, la photo de référence ne
  s'affiche que si vous n'avez aucune photo personnelle (pièce, produit ou photothèque).
- **Sur les annonces, automatiquement** : un produit **sans aucune photo** reçoit la photo de
  référence compatible quand vous préparez ses annonces (ou en ouvrant l'atelier d'annonces),
  **seulement si son usage commercial est autorisé**, et **jamais pour l'écran ni le clavier /
  top case**. Elle devient la photo du produit (× pour la retirer) et la description dit
  « photos représentatives ». eBay demande au moins une photo de la vraie pièce pour un article
  d'occasion : ajoutez-la avant de publier.
- Accord écrit obtenu d'une source : « J'ai l'accord écrit d'une source » (avec la preuve) fait
  passer ses images en usage autorisé.
- **Source et droits** : chaque image garde sa page d'origine, sa licence et l'usage commercial
  permis. Meifixes et iFixit : tous droits réservés (les conditions de Meifixes interdisent la
  reproduction sans accord écrit) ; les images sont donc marquées « usage commercial interdit »
  (aide interne seulement). Demandez-leur un accord écrit avant tout autre usage.
- **Vos propres photos de référence** : « Ajouter ma propre photo de référence » (type de pièce,
  références vérifiées par vous) : elles sont marquées « usage commercial autorisé ».

Mise à jour du catalogue (développeurs) : `python outils/catalogue_meifixes.py` (MacBook) et
`python outils/catalogue_ifixit_iphone.py` (iPhone).

### Supprimer un Mac, une palette ou une pièce

Pour une erreur de saisie ou un import en double :

- **un Mac** : bas de sa fiche → **Supprimer MAC-…** (ses pièces partent avec lui) ;
- **plusieurs Mac** : sur la palette, cochez-les → **Supprimer les Mac cochés** ;
- **une palette entière** : bas de la page de la palette → tapez son code pour
  confirmer → **Supprimer la palette** (Mac, pièces, documents, frais, imports) ;
- **une pièce** : bas de sa fiche → **Supprimer P-…**.

Garde-fous : une pièce **vendue**, **réservée** pour une commande eBay, liée à une
vente ou **en vente sur eBay** (seule ou dans la quantité d'un produit en ligne)
bloque la suppression — la page dit laquelle et quoi faire. Une **sauvegarde
complète** est faite juste avant (Sauvegardes → « Avant suppression » : on peut
tout restaurer), l'historique garde la trace (« MAC-012 supprimé par Ali — 3
pièces ») et les codes ne sont **jamais réutilisés**. Une étiquette d'un objet
supprimé, scannée, affiche « MAC-012 a été supprimé le … par … ».

### Les modes de la page Zebra

| Mode | Ce qu'il fait |
|---|---|
| **Rechercher** | n'importe quelle étiquette ou n° de série : fiche complète, **emplacement**, diagnostic, grade, origine, et la chaîne PALETTE → MAC → PIÈCE → PRODUIT → ANNONCE ; historique ; boutons Photos et Réimprimer |
| **Ranger** | scanner un bac, puis les pièces qui y vont |
| **Déplacer** | scanner l'étiquette du bac, puis indiquer son nouvel emplacement : ses pièces suivent |
| **Commande** | préparer une vente eBay : scanner la pièce mise dans le colis (voir ci-dessous) |
| **Sortie** | sortir une pièce du stock (vendue ailleurs, rebut) |

Chaque action est notée dans l'historique avec le prénom de l'opérateur.

## eBay : connexion, annonces en masse, ventes

### Connexion du compte (une seule fois)

**Si EBAY MANAGER est configuré sur ce PC, il n'y a rien à faire** : le logiciel
reprend tout seul son Client ID, son Client Secret, son RuName, la connexion au
compte et les politiques de vente (bouton **Paramètres → eBay → Reprendre les
réglages d'EBAY MANAGER** pour le refaire). **EBAY MANAGER n'est jamais modifié**,
les deux logiciels utilisent le même compte en même temps.

Sinon, **Paramètres → eBay** : identifiants de l'application (les mêmes que dans
EBAY MANAGER), puis **Connecter mon compte eBay** (une fenêtre eBay s'ouvre ;
connectez-vous et acceptez). Choisissez ensuite les politiques de livraison,
paiement, retour et l'emplacement d'expédition.

### Préparer 50 à 100 annonces d'un coup

1. **Annonces eBay → À mettre en vente** : les produits en stock sans annonce.
   Cochez-en autant que vous voulez (« tout cocher ») → **Préparer la sélection**
   (ou depuis **Pièces** → **Préparer les annonces**).
2. Le logiciel prépare chaque annonce **à partir des données enregistrées** :
   - **titre** de 80 caractères maximum, par exemple
     `ORIGINAL Apple MacBook Air A1466 Écran LCD Complet Silver Grade A` ;
     **le mot ORIGINAL n'apparaît que si l'origine Apple est prouvée** (sinon il
     est refusé, même tapé à la main) ;
   - **description** (modèle compatible, grade expliqué, état, origine,
     provenance des photos) ;
   - **catégorie eBay**, **caractéristiques** (Marque, Modèle compatible, Gamme…
     uniquement depuis ce qui est connu ; jamais une valeur inventée), **état**
     selon le grade ;
   - **prix** : le dernier prix utilisé pour ce produit ou un produit identique ;
   - **photos** du produit, de la photothèque ou d'une pièce ;
   - **quantité** = nombre de pièces disponibles du produit.
3. **Revue (atelier d'annonces)** : toutes les annonces prêtes sur une page. Pour
   chaque ligne il ne reste que l'essentiel : **titre**, **prix**, **SKU** et
   **photos**. Le bouton **Photo / Ajouter** de la ligne envoie les photos au produit
   **sans quitter la page** (elles apparaissent aussitôt). État et catégorie sont
   repliés dans « État, catégorie ». Ce qui bloque est signalé (photo manquante, prix
   vide, titre trop long, ORIGINAL sans preuve…).
4. **Publier la sélection** : cochez (10, 50 ou plus) et publiez ; la publication se
   fait en arrière-plan avec une barre de progression. Les annonces refusées par eBay
   passent en *Erreur* avec le message d'eBay.
5. **Retirer la sélection** : en bas de la même page, la liste **En ligne sur eBay**.
   Cochez puis **Retirer la sélection** : les annonces sont terminées sur eBay, les
   pièces restent en stock et l'annonce revient dans la liste (badge « retirée
   d'eBay ») pour être republiée plus tard. Pratique pour un essai : publiez
   quelques annonces, vérifiez-les sur eBay, retirez-les.

**SKU (nom du bac)** : vide = automatique (code du produit, avec le préfixe du poste).
Tapez le nom du bac (lettres, chiffres, tiret, point, souligné ; 38 caractères ; pas
d'espace) dans la revue ou sur la page de l'annonce. **Plusieurs annonces peuvent avoir
exactement le même SKU** (« X-01 » partout, comme dans le Seller Hub) : ces annonces sont
publiées par l'API Trading d'eBay, où le SKU est une simple étiquette, et suivies par leur
n° d'annonce (quantités, retrait, ventes). Une fois l'annonce en ligne le SKU ne change plus :
retirez-la, changez le SKU, republiez.

**Description « boutique »** (par défaut) : en-tête avec logo et nom de la boutique
(SNOWOLF, « VENDEUR FRANÇAIS »), titre, tableau des caractéristiques (pièce, grade,
taille, couleur, référence…), compatibilité (pour un écran, les autres références
qui montent le même écran d'après les numéros Apple 661-…), état et grade, livraison,
retours 30 jours, pied de page. Seules les informations enregistrées sont écrites ;
« les photos montrent la pièce exacte » n'apparaît que si c'est vrai, sinon « photos
représentatives ». Nom, logo, accroche, textes de livraison et de retours, ou retour à
la présentation simple : **Paramètres → eBay → Présentation des descriptions**. Les
annonces déjà préparées gardent leur texte : « Modifier les annonces cochées →
Régénérer la description » pour les mettre au nouveau modèle.

Chaque produit a aussi sa page d'annonce détaillée (photos, caractéristiques,
aperçu de la description, publier, mettre à jour, retirer).

### Les quantités suivent le stock

Une pièce ajoutée au produit, vendue, réservée, sortie ou mise au rebut :
la quantité eBay est corrigée **automatiquement** à chaque synchronisation (et
avec le bouton **Mettre à jour les quantités**). eBay reçoit les nouvelles quantités
par lots de 25.

### Ventes eBay et préparation des colis

Les ventes sont relues toutes les 3 minutes. Pour une vente d'un produit `PR-…` :

1. une pièce du produit est **réservée** (une pièce déjà rangée d'abord, avec son
   **bac et son emplacement** affichés dans **Ventes eBay**) ;
2. au Zebra, mode **Commande**, scannez la pièce mise dans le colis : elle sort du
   stock (« vendue », avec la commande et l'acheteur dans son historique). Si
   vous prenez **une autre pièce identique** (même produit), elle la remplace et
   la pièce réservée reste en stock. Une pièce qu'aucune commande n'attend est
   refusée ;
3. si la commande est **annulée**, les pièces réservées reviennent en stock.

**Contrôle du colis (preuve d'envoi)** : dans *Ventes eBay*, bouton **« Contrôler
le colis »**. Scannez (douchette, Zebra ou clavier) la pièce que vous mettez dans le
colis : le logiciel affiche en grand **« OK — c'est bien la bonne pièce »** (vert) ou
**« NON — ce n'est pas la bonne pièce »** (rouge) avec la raison (autre produit,
réservée pour une autre commande, colis déjà complet, commande annulée…). Une pièce
identique (même produit) est acceptée et remplace la réservée. Chaque scan, OK ou
non, est gardé avec la date et l'opérateur (« Preuves de contrôle ») ; la vente est
ensuite marquée **contrôlé** dans la liste.

Les annonces faites avant le logiciel (EBAY MANAGER, site eBay) sont visibles
dans l'onglet *Tout le compte eBay* ; celles par pièce de la version 0.3 continuent de
fonctionner (onglet *Pièces*).

## Copier des annonces par leur lien (vers votre compte ou celui d'un autre)

**Annonces eBay → « Copier des annonces ».**

1. Collez un ou plusieurs liens, un par ligne (400 annonces au maximum par lot) :
   - une annonce : `https://www.ebay.fr/itm/…` ou juste son numéro ;
   - une recherche : `https://www.ebay.fr/sch/i.html?_ssn=snowolf_store&_nkw=ecran+redmi` (vendeur + mots) ;
   - une catégorie eBay (`…/b/…`) ou une boutique (`…/str/…`).
   Pour une **catégorie de boutique**, si rien n'est trouvé, faites une recherche dans la boutique et collez ce lien.
   **Par pages** : si le lien contient `_ipg=120` (120 objets par page sur eBay), SNOWOLF prend seulement cette
   page de 120. Pour la suivante, ajoutez `&_pgn=2` à la fin du lien, puis `&_pgn=3`… Les annonces sont prises
   des plus récentes aux plus anciennes, donc deux pages ne se chevauchent jamais.
   **Déjà copiées** : SNOWOLF retient les annonces déjà mises dans un fichier ou déjà publiées. Dans les lots
   suivants, elles arrivent **décochées**, avec la mention « déjà mise dans un fichier le… ».
   « Retirer les … déjà copiées » les enlève du lot ; « Oublier cette liste » efface cette mémoire.
   **Arrêter / vider** : pendant la lecture, « Arrêter ici » garde ce qui est déjà lu. « Tout décocher » décoche
   tout le lot, et « Nouveau lot » (en haut à droite) vide le lot entier. Le filtre « Neuf »
   (`LH_ItemCondition`) du lien est respecté.
2. Choisissez **le compte qui reçoit** : votre compte, ou un **autre compte** (voir plus bas).
3. « Lire les annonces » : titre, description, catégorie, état, caractéristiques, **toutes les photos**, quantité.
   Une annonce dont le titre est déjà en ligne sur le compte est décochée.
4. Réglez les conditions de vente (expédition, retours, paiement). Modifiez si besoin les prix (un par un, ou
   « Ajuster les prix » en %), les quantités et les titres.
5. **« Vérifier chez eBay »** : eBay contrôle chaque annonce et donne les frais, **sans rien publier**.
6. **« Publier les annonces cochées »** : les photos sont **recopiées chez eBay au nom du compte qui reçoit**. Elles
   lui appartiennent ensuite, même si l'annonce d'origine disparaît. L'annonce est créée et son lien s'affiche.
   Republier ne recrée jamais une annonce déjà copiée.

### Un fichier pour un autre compte (rien n'est connecté)

Pour un compte sur un autre PC, un autre réseau, sans SNOWOLF, et sans relier les comptes :

1. « Copier des annonces » : collez les liens (ou les numéros d'annonce, par exemple la colonne « Item number »
   du rapport « Toutes les annonces actives » d'eBay), cochez **« Un fichier pour un autre compte »**, puis
   « Lire les annonces ».
2. Écrivez les noms exacts de **ses** conditions de vente, son code postal et sa ville. Ajustez prix et quantités.
3. « Créer le fichier pour l'autre compte », puis « Télécharger ». Le zip contient un CSV par catégorie (format
   du modèle officiel eBay France : description, caractéristiques, état, prix, quantité, **liens des photos**),
   les photos en grand et un LISEZ-MOI.
4. Envoyez le zip. L'autre personne va sur ebay.fr → Seller Hub → Rapports → Importations et importe chaque CSV.
   eBay recopie les photos sur son compte pendant l'import, puis donne un rapport ligne par ligne.

Le rapport « Toutes les annonces actives » téléchargé depuis eBay ne contient ni photos, ni description, ni
caractéristiques : il ne sert pas à recréer les annonces. Le fichier de SNOWOLF, lui, contient tout.

### Copier vers le compte de quelqu'un d'autre (il n'a pas SNOWOLF)

Bloc « Autre compte eBay » de la même page :

1. « Obtenir le lien de connexion eBay » : envoyez ce lien au propriétaire du compte (WhatsApp, mail…), ou ouvrez-le
   dans une fenêtre privée s'il est à côté de vous.
2. Il se connecte à **son** compte eBay et accepte. eBay affiche une page « autorisation acceptée ».
3. Il vous renvoie **l'adresse complète** de cette page (elle contient `code=`). Collez-la tout de suite (le code
   expire en 5 minutes), puis « Connecter l'autre compte ».
4. Indiquez son code postal et sa ville d'expédition, puis « Relire ses conditions de vente ».

Votre compte principal, le stock, les ventes et la synchronisation ne changent pas. Les copies sur l'autre compte
n'entrent pas dans vos annonces. « Déconnecter » retire l'accès à tout moment.

Règle eBay : pas le même objet en vente sur deux comptes à la fois.

## Trier et filtrer les annonces

**Annonces eBay → « Tout le compte eBay ».** Chaque annonce est classée d'après son titre :

- **marque** : Apple, Samsung, Xiaomi/Redmi/Poco, Motorola, Oppo, Honor, Wiko, Nintendo… ;
- **appareil** : téléphone, tablette, MacBook, console, TV… ;
- **pièce** : écran, batterie, caméra, nappe, connecteur de charge, carte mère, clavier/top case… ;
- **qualité** : original, reconditionné, compatible (Incell/TFT) ;
- **grade** : A, B, C.

Cliquez sur une marque, puis affinez par appareil, pièce, qualité, grade, stock (1 restant, épuisé), ventes
(jamais vendues), ancienneté (en ligne depuis plus de 90 jours…) et prix minimum/maximum. Chaque choix affiche le
nombre d'annonces qu'il donne. Tri : récentes, anciennes, prix, plus vendues, plus de stock, titre. La recherche
accepte plusieurs mots dans n'importe quel ordre (« redmi 10 ecran »).

## Sauvegarde de toutes vos annonces eBay (sur le PC)

**Annonces eBay → « Sauvegarde des annonces »** (sur le PC du logiciel seulement).

Si eBay retire vos annonces (contrôle du compte, coordonnées…), leurs photos hébergées chez eBay peuvent disparaître
avec elles. Cette page garde **tout** sur le PC, pour chaque annonce en ligne : titre, SKU (libellé personnalisé), prix,
quantité, catégorie, état, caractéristiques, description complète, conditions de vente, lieu, la réponse eBay complète
et **toutes les photos en grand**. Rien n'est modifié sur eBay : le logiciel ne fait que lire.

- **Sauvegarder mes annonces maintenant** : la première fois, comptez 1 à 2 heures pour 3 000 annonces (en tâche de
  fond, vous pouvez travailler). Ensuite seules les annonces **nouvelles, modifiées, incomplètes** ou vieilles d'un mois
  sont relues : c'est rapide. « Arrêter » garde ce qui est fait ; la sauvegarde suivante reprend où elle s'était arrêtée.
- **Automatique** : chaque semaine (dimanche 21 h par défaut, réglable). Si le logiciel était fermé, elle se fait à sa
  réouverture. eBay limite les lectures par jour : si la limite est atteinte, la suite se fait le lendemain, toute seule.
- **Annonces plus en ligne** : jamais effacées de la sauvegarde ; elles sont marquées « plus en ligne depuis le … »
  (filtre « Plus en ligne »).
- **Copie de sécurité** : indiquez un dossier OneDrive, Google Drive ou un disque externe : après chaque sauvegarde,
  les fichiers nouveaux y sont copiés. Fortement conseillé (si le PC tombe en panne).
- **Tout mettre dans un fichier (zip)** : inventaire Excel, fichiers d'import eBay France (dossier `republier/`, avec
  vos conditions de vente) et toutes les photos. **Liste Excel** : juste l'inventaire. **Ouvrir le dossier** : le dossier
  `archive_ebay` des données du logiciel.
- **Remettre en ligne** : cochez des annonces puis « Remettre en ligne » : elles arrivent dans « Copier des annonces »
  avec les **photos envoyées depuis le PC** (même si eBay les a supprimées). Rien n'est publié avant « Publier » ;
  celles déjà en ligne sont décochées.
- Cliquez sur un titre pour voir l'annonce sauvegardée : photos, caractéristiques, conditions de vente, description.

## Concurrence : qui vend moins cher, qui vend le plus

**Annonces eBay → « Concurrence »**, ou le bouton **« Comparer »** sur chaque annonce de « Tout le compte eBay ».
Vous pouvez aussi demander à Wolfy, par exemple « qui vend moins cher que moi sur les écrans Redmi ? » ou
« analyse mes batteries Samsung ».

- **Comparer une pièce** : les autres annonces en ligne de la même pièce, triées par prix livré (prix + port).
  Pour chacune : le vendeur, ses évaluations et son pays. Pour les 12 moins chères, le **nombre déjà vendu**
  quand eBay le donne. Vous voyez votre place (« 3ᵉ sur 8 »), le moins cher, le prix médian et un
  **prix conseillé** (juste sous le moins cher fiable, c'est-à-dire au moins 50 évaluations et 97 % positives).
- **Passer mes annonces en revue** : choisissez une marque, une pièce ou des mots. SNOWOLF compare jusqu'à 40 de
  vos annonces (les plus vendues d'abord) et liste celles où un concurrent est moins cher.

C'est en lecture seule : rien n'est modifié. Pour changer un prix, Wolfy le propose et attend votre « OK ».
Une recherche est gardée 6 heures pour ne pas épuiser le quota eBay. eBay ne donne que les annonces en ligne :
il ne donne pas l'historique des ventes terminées des autres vendeurs.

## Mode démonstration

Pour découvrir le logiciel, former quelqu'un ou essayer l'impression automatique
**sans rien toucher à votre vrai stock**.

**Ouvrir** : double-clic sur **`Stock Mac DEMONSTRATION.bat`** (à côté de l'exe),
ou **Paramètres → Pièces, grades & données → Ouvrir la démonstration**, ou en ligne de
commande `LogicielStock.exe --demo`. Une deuxième fenêtre « Stock Mac — DÉMONSTRATION »
s'ouvre ; votre logiciel habituel peut rester ouvert à côté.

**Ce qu'elle contient** (entièrement fictif, fournisseur « DÉMO – Fournisseur fictif ») :
deux palettes (`LOT-901` traitée, `LOT-902` reçue et à diagnostiquer), 12 Mac (deux avec
un défaut, un qui attend son démontage), environ 140 pièces, des bacs avec des pièces
rangées et deux batteries « à ranger », des produits avec leurs brouillons d'annonce,
des photos dessinées « PHOTO DE DÉMONSTRATION », trois ventes simulées (une déjà mise
au colis, deux à préparer au Zebra) et des frais de palette pour la rentabilité.

**Pourquoi on ne peut pas la confondre avec le vrai stock** :

- elle travaille dans un **dossier à part** (`donnees-DEMO`, à côté de `donnees`) : votre
  base n'est **ni ouverte ni modifiée**. Seul le format de vos étiquettes est lu (en
  lecture seule) pour que les étiquettes de démonstration sortent au bon format ;
- un **bandeau orange « MODE DÉMONSTRATION »** est sur toutes les pages, y compris
  sur le Zebra, et le titre des fenêtres commence par « DÉMO » ;
- ses codes sont à part (`LOT-901`, `MAC-901`, `P-900001`, `PR-90001`, `BAC-ECR-91`) et
  **chaque étiquette imprimée porte « DÉMO »** ;
- **eBay est coupé** : pas de connexion au compte, pas de reprise d'EBAY MANAGER, aucune
  requête envoyée, rien de publié ni retiré. Les annonces se préparent et se contrôlent
  normalement, seul l'envoi est refusé ;
- elle n'imprime pas d'elle-même : l'impression automatique y est décochée au départ ;
- une sauvegarde de la démonstration ne peut pas être restaurée dans le vrai logiciel,
  ni l'inverse ;
- elle écoute sur le port 8775 (le Zebra s'y connecte à `http://<PC>:8775/scan`) ; le vrai
  logiciel reste sur 8765.

**Remettre à zéro** : bouton du bandeau orange → tout ce qui a été fait dans la
démonstration est effacé et le jeu d'origine revient. Pour la supprimer complètement,
fermez-la et supprimez le dossier `donnees-DEMO`.

## Procédure de test en 14 étapes

À faire une fois, dans l'ordre, la première fois que vous installez la 1.1. Chaque
étape dit **quoi faire**, **ce qui doit se passer** et **que faire si ça ne marche
pas**. Les étapes 7, 8, 11 et 12 se font dans la **démonstration** (rien ne touche au vrai
stock) ; les autres dans votre logiciel habituel. Notez ce qui ne va pas : le message
exact et la page.

### 1. Première installation

- **Faire** : fermez l'ancien Stock Mac. Copiez `LogicielStock.exe` et
  `Stock Mac DEMONSTRATION.bat` dans votre dossier (par exemple `C:\LogicielStock\`, à côté
  du dossier `donnees` existant). Double-cliquez sur l'exe. Si Windows le demande,
  autorisez l'accès aux **réseaux privés**.
- **Attendu** : la fenêtre « Stock Mac » s'ouvre sur le tableau de bord ; en bas du menu,
  **Version 1.1.0**.
- **Si ça bloque** : « WebView2 n'est pas installé » → le logiciel s'ouvre dans le
  navigateur en attendant ; installez *Microsoft Edge WebView2 Runtime* (gratuit, site de
  Microsoft). « Port déjà utilisé » → un autre programme occupe le port 8765 : fermez-le
  ou lancez l'exe avec `--port 8766`. Les détails sont dans `donnees\journal.txt`.

### 2. Récupérer les anciennes données

- **Faire** : rien de plus que l'étape 1 — la 1.1 doit être lancée **dans le même dossier**
  que la 1.0 (celui qui contient `donnees`). Ouvrez ensuite **Paramètres → Sauvegardes &
  fiabilité**.
- **Attendu** : palettes, Mac, pièces, bacs, produits, annonces, ventes et réglages sont
  tous là, avec les mêmes codes (comparez les chiffres du tableau de bord avec ceux de la
  1.0). Dans l'historique des sauvegardes, une sauvegarde **« avant-maj »** a été faite
  automatiquement juste avant la mise à jour de la base. **Vérifier la base** ne signale
  aucun problème.
- **Si ça bloque** : rien n'est perdu. Des chiffres différents → ne travaillez pas
  dessus et notez-les. Pour revenir à la 1.0 : fermez la 1.1, ouvrez l'archive
  `donnees\sauvegardes\…-avant-maj.zip`, remettez son `stock.db` dans `donnees` et relancez
  l'ancien exe.

### 3. Vérifier la base Apple

- **Faire** : **Base de données Apple**. Regardez la barre **Fiabilité**, puis le filtre
  **À confirmer**. Ouvrez les modèles que vous traitez le plus (A1466, A1708, A2337…) et
  comparez année, couleurs, RAM et SSD avec vos Mac ou les pages Apple
  « Identifier votre modèle ». Pour une information juste : cochez-la dans **Fiabilité des
  informations**, choisissez « vérifié », indiquez la source (adresse de la page Apple, ou
  « constaté sur MAC-045 ») et enregistrez.
- **Attendu** : l'information passe en *vérifié* avec la source, la date et votre nom ;
  la barre de fiabilité avance. Les informations livrées avec le logiciel restent
  *possible* tant que vous ne les avez pas confirmées.
- **Si ça bloque** : une information fausse → corrigez-la dans la fiche (en indiquant d'où
  vient la correction). Un modèle absent → **Créer la fiche** (depuis la réception ou la
  carte « Références absentes »).

### 4. Brancher la DYMO 450 Twin Turbo

- **Faire** : installez le pilote DYMO (DYMO Connect for Desktop, ou DYMO Label
  Software 8.7), branchez la DYMO en USB, chargez les deux rouleaux. **Paramètres →
  Imprimante DYMO & étiquettes** : mode **DYMO**, choisissez la DYMO dans la liste.
- **Attendu** : en bas du menu, le voyant **Étiquettes** n'indique plus « DYMO absente ».
- **Si ça bloque** : la DYMO doit apparaître dans Windows (Paramètres → Imprimantes et
  scanners), ni en pause ni hors connexion. Après l'installation du pilote, rebranchez
  le câble et attendez quelques secondes.

### 5. Test du rouleau gauche

- **Faire** : **Paramètres → Rouleaux de la DYMO 450 Twin Turbo** : vérifiez le format du
  rouleau gauche (57 × 32 mm par défaut), puis **Enregistrer et imprimer un test** sur le
  rouleau gauche.
- **Attendu** : une seule étiquette sort, **du rouleau gauche**, sans fenêtre Windows :
  QR code, `P-000245`, « TEST — Rouleau gauche », rien de coupé. Le QR se lit au Zebra.
- **Si ça bloque** : elle sort à droite → le rouleau choisi pour les pièces est inversé
  (réglage « Rouleau des QR codes des pièces »). Texte coupé ou décalé → corrigez
  largeur, hauteur et « Format de papier du pilote » selon vos étiquettes. Rien ne sort →
  **File d'impression** : le message dit pourquoi.

### 6. Test du rouleau droit (seulement avec le réglage « Les deux rouleaux »)

- Par défaut, le rouleau droit n'est **jamais** utilisé : rien ne doit en sortir.
- **Faire** (si vous choisissez « Les deux rouleaux ») : même chose avec **Enregistrer et imprimer un test** sur le rouleau droit.
- **Attendu** : l'étiquette sort **du rouleau droit** (« TEST — Rouleau droit »).
- **Si ça bloque** : mêmes réponses qu'à l'étape 5.

### 7. Test de l'impression automatique (dans la démonstration)

- **Faire** : ouvrez la démonstration. **Paramètres → Automatismes** : cochez
  **Imprimer automatiquement à la validation** et enregistrez. **Démontage** → `MAC-908`
  (le Mac qui attend) → **Valider le démontage**.
- **Attendu** : environ une seconde après, les étiquettes des pièces créées sortent
  toutes seules, sans fenêtre ni clic, marquées **« DÉMO »** avec des codes `P-9…`. Dans
  **File d'impression**, elles passent à « imprimée ». Aucune n'est imprimée deux fois.
- **Si ça bloque** : **File d'impression** affiche l'état de chaque étiquette et le message
  de l'imprimante. Vérifiez que le mode est bien **DYMO** (et pas « navigateur »).

### 8. Test d'interruption d'impression (dans la démonstration)

- **Faire** : débranchez le câble USB de la DYMO. Sur la fiche d'un produit de la
  démonstration, cliquez **Réimprimer les … QR** (plusieurs étiquettes). Attendez 30
  secondes, puis rebranchez la DYMO.
- **Attendu** : pendant la coupure, les étiquettes restent **en attente** (voyant orange,
  « DYMO absente ») ; rien n'est perdu ni marqué imprimé. Une fois rebranchée, elles
  sortent **toutes seules**, chacune **une seule fois**.
- **Si ça bloque** : une étiquette en **erreur** → **File d'impression → Relancer les
  erreurs**. Si Windows garde un travail bloqué, videz la file d'attente de la DYMO dans
  Windows puis relancez.

### 9. Connecter le Zebra

- **Faire** : **Paramètres → Téléphone Zebra** : scannez le QR code de la page avec le Zebra
  (même Wi-Fi que le PC) ou tapez l'adresse indiquée (`http://<PC>:8765/scan` ; pour la
  démonstration, `:8775`). Réglez DataWedge comme indiqué (comme EBAY MANAGER).
- **Attendu** : sur le Zebra, **Connecté au PC** (point vert) ; sur le PC, en bas du menu,
  **Zebra : connecté**.
- **Si ça bloque** : PC et Zebra sur le même Wi-Fi ; pare-feu → réseaux privés autorisés
  ou commande à copier sur cette même page ; adresse du PC changée → réservez-lui une
  adresse fixe dans la box.

### 10. Scanner une pièce

- **Faire** : au Zebra, mode **Rechercher**, gâchette sur une étiquette de pièce (une
  étiquette de test ou de démonstration convient).
- **Attendu** : la fiche s'affiche aussitôt : palette → Mac → pièce → produit, statut et
  emplacement.
- **Si ça bloque** : rien ne se passe → profil DataWedge (sortie clavier + touche Entrée).
  Code mal lu → nettoyez l'étiquette, éloignez un peu le Zebra ; un code tapé avec un
  clavier QWERTY est corrigé tout seul.

### 11. Ranger dans un bac (dans la démonstration)

- **Faire** : imprimez l'étiquette du bac `BAC-BAT-91` (fiche du bac → **Étiquette du bac**) et celles des
  batteries « à ranger » (**Rangement**). Au Zebra, mode **Ranger** : scannez le
  bac, puis chaque batterie.
- **Attendu** : chaque scan confirme « rangée dans BAC-BAT-91 » avec l'emplacement ; sur le
  PC, les batteries ne sont plus « à ranger ».
- **Si ça bloque** : « ce bac est réservé à la catégorie … » → prenez le bac du bon type.
  Pièce réservée ou vendue → le message dit pourquoi elle ne peut pas être rangée.

### 12. Préparer une commande (dans la démonstration)

- **Faire** : **Ventes eBay** : les commandes simulées `DEMO-00002` et `DEMO-00003` sont
  à préparer, avec la pièce réservée et son bac. Au Zebra, mode **Commande** : scannez la
  pièce réservée (étiquette réimprimée depuis sa fiche).
- **Attendu** : « P-9… préparée — commande DEMO-00002 » ; la pièce sort du stock (vendue, avec la commande et
  l'acheteur dans son historique). Une pièce **identique** prise à la place la remplace ;
  une pièce qu'aucune commande n'attend est **refusée**.
- **Si ça bloque** : « Aucune commande en attente » → ce n'est pas une pièce de ce produit.

### 13. Connecter eBay (dans votre logiciel habituel)

- **Faire** : **Paramètres → eBay**. Si EBAY MANAGER est installé sur ce PC : **Reprendre
  les réglages d'EBAY MANAGER**. Sinon : identifiants de l'application, puis **Connecter
  mon compte eBay** (une fenêtre eBay s'ouvre, acceptez). Ensuite **Relire politiques et
  emplacements** et choisissez-les.
- **Attendu** : « Connecté en tant que *votre pseudo* ». Après quelques minutes :
  **Annonces eBay → Tout le compte eBay** montre vos annonces existantes et **Ventes eBay** vos
  ventes récentes. La connexion seule ne modifie rien sur eBay, et EBAY MANAGER n'est
  pas modifié.
- **Si ça bloque** : le message d'eBay s'affiche en haut de la page. Connexion expirée ou
  refusée → **Connecter mon compte eBay** à nouveau. Pas de politiques → créez-les sur eBay
  (politiques de vente), puis **Relire**.

### 14. Publier quelques annonces de test

Ce sont de **vraies annonces** sur votre compte : un acheteur peut les acheter.

- **Faire** : choisissez **un** produit peu cher avec une photo. **Atelier d'annonces** :
  cochez-le, **Quantité maximale = 1**, vérifiez titre, prix, état et l'**aperçu**, puis
  **Publier la sélection**. Contrôlez l'annonce sur eBay (titre, catégorie,
  caractéristiques, photos, état, prix, quantité 1). Si tout est juste, laissez-la ou
  **Retirer l'annonce** (page d'annonce du produit). Recommencez ensuite avec 2 ou 3
  produits.
- **Attendu** : le n° d'annonce s'affiche ; l'annonce est visible sur eBay avec quantité 1.
  Après un retrait, l'annonce est terminée sur eBay et les pièces restent en stock.
- **Si ça bloque** : une annonce refusée passe dans l'onglet **Erreurs** avec le message
  d'eBay (caractéristique obligatoire, catégorie, photo…) : corrigez puis republiez.

## Mise à jour du logiciel en un clic

Plus besoin d'aller chercher un nouvel exe sur GitHub à chaque modification : **le logiciel
se met à jour lui-même**. Il faut seulement installer **une dernière fois à la main** un exe
qui contient cette fonction (version 1.1.0, n° de fabrication affiché en bas du menu de
gauche). Ensuite :

1. À chaque modification, GitHub fabrique l'exe, le **vérifie** (démarrage, pages,
   démonstration, impression Windows, facture PDF, fenêtre, et un essai complet de mise à
   jour sur Windows) et seulement alors le **publie** comme nouvelle version.
2. Stock Mac regarde s'il y a une nouvelle version **au démarrage puis toutes les 6 heures**
   (aucun compte ni mot de passe : il lit la liste publique des versions). Un bandeau
   s'affiche : **« Nouvelle version disponible — Voir et installer »**. La page
   **Paramètres → Mise à jour** (ou le numéro de version en bas du menu) montre la version
   installée, les nouveautés et un bouton **Vérifier maintenant**.
3. **Mettre à jour maintenant** : le logiciel
   - fait une **sauvegarde complète** de vos données (type *Avant mise à jour*, dans
     Paramètres → Sauvegardes) ;
   - télécharge la nouvelle version et **vérifie son empreinte** (un fichier abîmé ou
     incomplet est refusé, rien n'est remplacé) ;
   - se ferme, remplace l'exe et **redémarre tout seul** sur la nouvelle version (avec les
     mêmes options, par ex. la démonstration). Comptez une minute. Le bandeau
     « Mise à jour installée » confirme.
4. **Si la nouvelle version ne démarre pas** dans les 2 minutes, l'ancienne est **remise
   automatiquement** et relancée, avec le message « L'ancienne version a été remise, rien
   n'est perdu ».

Bon à savoir :

- Vos données (`donnees`) ne sont jamais touchées par la mise à jour ; seul l'exe change.
- La version précédente est gardée dans `donnees\mise-a-jour\version-precedente.exe` :
  pour revenir en arrière à la main, fermez le logiciel et remettez ce fichier à la place de
  `LogicielStock.exe` (renommé). Le déroulement est noté dans `donnees\mise-a-jour\journal.txt`.
- Le dossier de l'exe doit être **modifiable** (Bureau, Documents, un dossier à vous — pas
  `C:\Program Files`) ; sinon le logiciel le dit et ne fait rien.
- **Fermez la démonstration** si elle est ouverte en même temps (même exe).
- Le logiciel ne suit que les versions de **sa** branche de développement (ici
  `stock-mac-1.1`) : jamais une version d'essai d'une autre branche.
- Sans Internet, rien ne se passe : le logiciel réessaiera plus tard.

## Mise à jour depuis la version 1.0 (ou 0.3)

Fermez l'ancien logiciel, remplacez l'exe **dans le même dossier** (celui qui contient
`donnees`) et relancez-le. Au premier démarrage :

- une **sauvegarde complète** de l'ancienne base (base, documents, photos) est faite
  **avant toute modification** : `donnees\sauvegardes\stock-…-avant-maj.zip`, visible et
  restaurable dans **Paramètres → Sauvegardes & fiabilité** ; elle n'est jamais supprimée
  automatiquement ;
- la base est mise à jour **sans perte** : seules des tables et des colonnes sont
  ajoutées ; palettes, Mac, pièces, codes et QR, bacs, produits, photos, annonces, ventes,
  historique et réglages restent tels quels ;
- **depuis la 1.0** : les fiches Apple que vous aviez **créées et cochées « vérifiées »**
  le restent (information par information). Les fiches livrées avec le logiciel, que la
  1.0 marquait vérifiées d'office, repassent à *possible* (vos retouches sont gardées) en
  attendant votre confirmation. Les numéros de carte mère déjà saisis sont gardés et notés
  *possible* (« saisi avant la version 1.1, source non notée ») ;
- **depuis la 0.3** : les tests de l'ancien diagnostic sont recopiés dans le diagnostic
  détaillé ; les anciennes pièces gardent leur code et leur QR mais, leur grade (et souvent
  la référence de leur Mac) n'étant pas notés, elles sont **« à compléter »** : indiquez la
  référence sur la fiche du Mac et le grade sur la fiche de la pièce, elle rejoint alors
  son produit. L'imprimante déjà réglée (Zebra) reste choisie ; passez en mode DYMO quand
  la DYMO est installée.

Pour revenir en arrière : fermez le logiciel, remettez le `stock.db` de l'archive
« avant-maj » dans `donnees` et relancez l'ancien exe.

## Ce qui a été vérifié, ce qui reste à essayer chez vous

Trois niveaux, à ne pas confondre : des **tests automatiques**, des **simulations** (de
faux eBay, fausse DYMO, faux Zebra) et des **tests sur votre vrai matériel**, que seul
vous pouvez faire.

**Tests automatiques** (refaits sur GitHub à chaque modification) — 358 tests :

- diagnostic par catégories et alertes (aucun point noté défectueux d'office) ; démontage
  en trois réglages, vérification sans rien écrire, Modifier, Annuler, Valider, pièce
  défectueuse récupérée = HS, pièce absente sans grade, saisies invalides refusées ;
  rangement en deux scans (scan manquant, code inconnu, bac à la place de la pièce,
  mauvaise catégorie de bac, pièce vendue : tous refusés sans rien écrire) ; recherche
  d'un MacBook par modèle ; mise à jour d'une base 1.0 sans perte (état et grade repris) ;
- réception (texte, Excel, CSV, PDF, contrôles de couleur, doublons), diagnostic,
  démontage, ensembles, preuve d'origine, démontage en série avec écran de contrôle et
  gabarits, modification groupée de Mac déjà démontés, regroupement en produits ;
- atelier d'annonces : modifications groupées, contrôle avant publication, fiches
  commerciales, aperçu ; annonces par produit, quantités, réservation, préparation au
  Zebra, annulation ;
- rentabilité : montants connus et estimés séparés, aucune répartition du prix d'achat
  entre les pièces, méthodes de valorisation, frais de lot, frais eBay répartis ;
- photos : partage strict (identique / à confirmer / interdit), photos manquantes ;
- base Apple : statut et source de chaque information, recherche, écarts, mise à jour
  depuis la 1.0 sans rien marquer « vérifié » à tort ;
- sauvegardes : automatiques, restauration contrôlée, vérification et réparation de la
  base, doubles clics, écritures simultanées ;
- interface : chaque action rapide mène à une page, aucune page n'affiche d'erreur
  technique ;
- mise à jour en un clic : choix de la bonne version (même branche, plus récente,
  complète), sauvegarde avant, fichier abîmé refusé sans rien remplacer, script de
  remplacement avec retour à l'ancienne version, messages après redémarrage ;
- mode démonstration : dossier à part, refus d'ouvrir une base réelle (qui n'est pas
  modifiée d'un octet), eBay coupé, « DÉMO » sur les étiquettes, remise à zéro,
  sauvegardes jamais mélangées ;
- migration d'une base 0.3 et d'une base **fabriquée avec le vrai code de la version
  1.0.0** (pas la vôtre : je n'y ai pas accès) — palettes, Mac, pièces rangées, annonce
  publiée, vente préparée, impressions, réglages DYMO : aucune ligne perdue ni modifiée,
  intégrité vérifiée, copie avant mise à jour créée, le travail continue normalement.

**Vérifié aussi** : toutes les pages ouvertes dans un vrai navigateur (Chromium), en
grand écran et en fenêtre étroite, sans débordement ni erreur, y compris la
démonstration ; l'exe Windows est fabriqué et démarré (normal et `--demo`), toutes les
pages répondent, la fenêtre WebView2 s'ouvre ; sur le Windows de GitHub, une mise à jour
complète est faite (l'exe est remplacé puis redémarre) ainsi qu'une mise à jour ratée
(l'ancienne version est remise et redémarre seule).

**Simulé seulement — ce ne sont pas des tests sur votre matériel** :

- **eBay** : tous les appels ont été vérifiés contre un **faux serveur** qui reproduit
  l'API eBay. **Aucune annonce n'a été publiée** et aucune requête n'est partie vers votre
  compte ;
- **DYMO** : le serveur de fabrication n'a pas de DYMO. L'exe y imprime réellement par le
  pilote Windows, sans fenêtre, avec exactement le même code que pour la DYMO, vers
  « Microsoft Print to PDF » et vers une imprimante « DYMO » d'essai qui écrit dans un
  fichier (vérification, rouleau gauche puis droit, suivi du travail Windows) ;
- **mise à jour en un clic** : essayée sur le Windows de GitHub, pas encore sur votre PC ;
  la toute première mise à jour chez vous est à surveiller (bandeau « Mise à jour
  installée » au redémarrage) ;
- **Zebra** : la page Zebra et ses modes ont été pilotés depuis un navigateur qui imite
  un téléphone ; DataWedge et la lecture des étiquettes n'ont pas pu être essayés ;
- **base Apple** : rien n'a été ajouté ni « vérifié » faute de pouvoir consulter les
  pages d'Apple ; c'est à vous de confirmer (étape 3).

**À faire sur votre matériel et votre compte** : la
[procédure de test en 14 étapes](#procédure-de-test-en-14-étapes) — en particulier la
DYMO (étapes 4 à 8), le Zebra (9 à 12) et eBay (13 et 14).

## Récupérer l'exe

L'exe est fabriqué automatiquement par GitHub à chaque modification. Une fois vérifié, il
est publié dans les **Releases** du dépôt (« Stock Mac 1.1.0 — n° … », fichier
`LogicielStock.exe`, sans compte GitHub) : c'est là que le logiciel va chercher ses
[mises à jour](#mise-à-jour-du-logiciel-en-un-clic). Le même exe reste aussi dans l'onglet
**Actions** → « Fabriquer LogicielStock.exe » → **Artifacts** → `LogicielStock-windows`
(connexion GitHub nécessaire).

## Donner le logiciel à quelqu'un (sans eBay, imprimante ni Zebra)

Chaque version publiée contient, à côté de `LogicielStock.exe`, un fichier
**`StockMac-partage.zip`** (page **Releases** du dépôt, sans compte GitHub). C'est le
**même logiciel**, prêt à envoyer :

- `Stock Mac/LogicielStock.exe` : le même exe (il reçoit aussi les mises à jour en un clic) ;
- `Stock Mac/donnees/` : une base **neuve et vide** (seule la base Apple de référence y est),
  créée de zéro sur GitHub : **aucune de vos données, aucun réglage ni aucune clé eBay** n'y est ;
- `Stock Mac/LISEZMOI.txt` : le mode d'emploi pour la personne.

Ce poste est déjà réglé dans **Paramètres → Ce poste** :
- **sans compte eBay** : menus, boutons, colonnes et annonces eBay masqués ; une pièce vendue
  se note sur sa fiche (ou en la scannant) avec « Vendue » ;
- **sans imprimante d'étiquettes** : rien ne s'imprime tout seul, « Imprimer » ouvre la fenêtre
  d'impression de Windows (n'importe quelle imprimante, ou « Microsoft Print to PDF ») ;
- **sans téléphone Zebra** : l'état du Zebra n'est plus affiché (une douchette USB ou le
  clavier fonctionnent toujours).

Tout le reste est identique : palettes, factures, MacBook, diagnostic, démontage, pièces,
photos, rangement, rentabilité, sauvegardes. Les cases se recochent à tout moment.
Le zip est fabriqué par `outils/preparer_partage.py` (vérifié par `tests/test_partage.py`).

## Un collègue sur le même compte eBay (son propre stock)

Il télécharge `LogicielStock.exe` (page **Releases**), le met dans un dossier à lui et le lance.
Ses données restent sur son PC ; vos deux stocks sont séparés.

1. **Avant sa première annonce** : **Paramètres → Ce poste → Préfixe eBay de ce poste** = `B`
   (laissez vide sur votre poste). Sans cela, son produit PR-00001 remplacerait sur eBay votre
   annonce PR-00001 : vos deux logiciels numérotent de la même façon. Avec le préfixe, ses
   références eBay deviennent B-PR-00001…, et chaque poste ne relit que **ses** annonces et **ses**
   ventes (celles de l'autre sont ignorées, ses pièces ne sont jamais réservées par vos ventes).
   Le préfixe se verrouille dès sa première annonce publiée.
2. **eBay, sans clés à copier** : sur **votre** poste, **Paramètres → eBay → Donner la connexion
   à un collègue** : choisissez un mot de passe, le fichier `connexion-ebay.stockmac` est créé
   (dans Téléchargements). Envoyez-lui le fichier, et le mot de passe **par un autre moyen** (SMS,
   appel). Chez lui : **Paramètres → eBay → Recevoir la connexion d'un collègue** → le fichier +
   le mot de passe → connecté (identifiants de l'application, connexion du compte, politiques et
   emplacement d'expédition). Le fichier est chiffré (scrypt + AES-GCM) : sans le mot de passe il
   est illisible. Il donne accès au compte : seulement à une personne de confiance. Pour lui retirer
   l'accès : retirez l'autorisation de l'application dans votre compte eBay, puis reconnectez votre poste.
3. **Sans Zebra** : son téléphone scanne avec l'appareil photo (Paramètres → Téléphone).
4. **Imprimante ordinaire** : rien à régler. Sans DYMO installée, « Imprimer » ouvre la fenêtre
   d'impression de Windows avec les étiquettes sur une **feuille A4** à découper (ou sur une planche
   d'étiquettes autocollantes A4). Paramètres → Imprimante → « Imprimer une étiquette de test » pour
   essayer les QR avec le téléphone.

Pour essayer sans rien publier : lancez `LogicielStock.exe --demo` (données fictives, eBay désactivé).

## Pour les développeurs

Python 3.11 ou plus récent.

```bash
pip install -r requirements.txt pytest
python lancer.py --navigateur   # http://localhost:8765 (la fenêtre n'existe que sous Windows)
python -m pytest -q             # tests
```

Fabriquer l'exe à la main sous Windows :

```bash
pip install pyinstaller
pyinstaller --noconfirm --onefile --windowed --name LogicielStock --icon stock/static/logiciel.ico --add-data "stock/templates;stock/templates" --add-data "stock/static;stock/static" --add-data "stock/schema.sql;stock" --add-data "stock/data;stock/data" --hidden-import win32print --hidden-import win32ui --hidden-import win32gui --hidden-import PIL.ImageWin --hidden-import openpyxl --hidden-import pypdf --hidden-import win32crypt --hidden-import clr --collect-all pythonnet --collect-all clr_loader --hidden-import webview.platforms.edgechromium lancer.py
```

| Fichier | Rôle |
|---|---|
| `lancer.py` | Point d'entrée de l'exe : serveur, fenêtre, contrôles de fabrication |
| `stock/bureau.py` | Fenêtre Windows (pywebview + WebView2), connexion eBay, instance unique |
| `stock/schema.sql`, `stock/migrations.py`, `stock/db.py` | Tables, mises à jour de la base sans perte, copie avant migration |
| `stock/apple.py`, `stock/data/apple_macbook.json` | Base Apple (modèles, couleurs, processeurs, cartes mères) |
| `stock/reception.py` | Lecture des listes fournisseurs (texte, Excel, CSV, PDF) et contrôles |
| `stock/atelier.py` | Diagnostic, plan et application du démontage, démontage en masse, gabarits |
| `stock/produits.py` | Regroupement des pièces identiques en produits, titres |
| `stock/photos.py` | Photos de pièces, produits, Mac et photothèque |
| `stock/services.py` | Règles communes (codes, bacs, rangement, sorties, historique, scans) |
| `stock/dymo.py` | DYMO par le pilote Windows (GDI) : rouleau, format, état, suivi des travaux |
| `stock/impression.py` | File d'impression : envoi, doublons, erreurs, relance ; Zebra ZPL |
| `stock/etiquettes.py` | Dessin des étiquettes (QR / Code 128) en image, ZPL et HTML |
| `stock/fiches.py` | Fiches commerciales par type de pièce (titre et description d'annonce sans code) |
| `stock/rentabilite.py` | Rentabilité des palettes : montants connus et estimés, marges |
| `stock/sauvegardes.py` | Sauvegardes automatiques et manuelles, vérification, restauration contrôlée |
| `stock/demo.py` | Mode démonstration : dossier séparé, jeu de données fictif, remise à zéro |
| `stock/web.py`, `stock/web_atelier.py`, `stock/web_ebay.py` | Pages du PC et API du Zebra |
| `stock/web_atelier_annonces.py`, `stock/web_rentabilite.py`, `stock/web_fiabilite.py` | Atelier d'annonces, rentabilité, sauvegardes et journal des erreurs |
| `stock/ebay/` | OAuth, appels eBay, annonces par pièce et par produit (`produits_ebay.py`), synchronisation, reprise d'EBAY MANAGER |
| `stock/templates/`, `stock/static/` | Écrans ; polices incluses (licence OFL), fonctionne sans Internet |
| `outils/Stock Mac DEMONSTRATION.bat` | Raccourci livré à côté de l'exe : ouvre la démonstration (`--demo`) |

Options de l'exe : `--port 8765`, `--navigateur`, `--serveur` (sans fenêtre),
`--demo` (démonstration : dossier `donnees-DEMO`, port 8775, eBay coupé).
Sans console, les messages vont dans `donnees\journal.txt`. Variable
`STOCK_DONNEES` pour placer les données ailleurs.

### Annonces d'écrans complets (titre, description, prix, livraison)

- **Titre** (80 caractères max, en français pour la recherche eBay) :
  `Écran ORIGINAL Apple MacBook Air 13" A1932 A2179 2018-2020 Gris Sidéral Grade A`. Il contient le modèle
  jumeau qui prend le même écran, les années, la couleur et le grade, puis le défaut principal s'il y a la place.
  S'il manque de la place, le défaut passe avant les années.
- **Description** : « FONCTIONNE PARFAITEMENT » (écran testé), le grade ne concerne que l'aspect, les défauts
  constatés, la compatibilité, la livraison en colis (Colissimo 5 €, Chronopost 13 €, international 15 €) et la
  facture avec TVA.
- **Prix conseillés** (TTC, à partir des ventes passées de la boutique), pré-remplis s'il n'y a pas déjà de prix :
  A1932/A2179 219 / 189 / 149 €, A1989 189 / 165 / 129 €, A2159 199 / 175 / 135 €, A1706/A1708 169 / 149 / 109 €
  (grades A / B / C). Dès qu'un prix est modifié, le suivant de même modèle et même grade reprend ce prix.
- **Livraison** : Paramètres → eBay → « Livraison des écrans complets (colis) » : la politique utilisée pour
  tous les écrans. Les autres pièces gardent la politique de livraison habituelle. TVA : 20 % par défaut.
- Annonces déjà préparées avant cette version : Atelier d'annonces → cocher → « Régénérer depuis la fiche ».


## Rapidité et fiabilité du poste de travail

- **Pages lentes** (Paramètres → Sauvegardes & fiabilité) : chaque page qui met plus d'une demi-seconde est notée. Copiez le relevé et envoyez-le pour corriger.
- **Miniatures** : les listes affichent des petites photos (gardées sur le PC), les grandes ne s'ouvrent qu'au besoin.
- **Index** de la base pour les listes et recherches (pièces, annonces, ventes) : créés tout seuls, sans toucher aux données.
- **Plus de rechargement surprise** : après une synchronisation eBay, un bouton « Actualiser » apparaît en bas à droite.
- **Sauvegarde à la fermeture** du logiciel, en plus de celle au démarrage et des sauvegardes régulières (seulement s'il y a eu du travail).
- **Grand écran** (21,5 pouces et plus) : la page utilise toute la largeur, texte un peu plus grand.

- **Étiquette des bacs sur la MakeID D50** : plus longue (26 × 60 mm par défaut, au choix 40 / 60 / 80 mm dans Paramètres), nom du bac en très gros et QR. Les pièces et écrans restent en 26 × 20 mm.
- **Scan d'un bac** (Zebra ou téléphone) : toutes les pièces du bac s'affichent (numéro, code, modèle, couleur, grade), y compris les réservées.
- **Nouveau bac à la réception** : juste après, une page demande son emplacement, ce qu'on y met et le nombre maximum de pièces (« Plus tard » possible).
- **Grades des écrans** (fiche à imprimer : `docs/grades-ecrans.pdf`) : A, B, C (marche, selon l'aspect), **D** petit défaut (bas de l'écran cassé, marche), **N** nappe, **E** eau, **X** écran noir, **HS** autre panne. N, E, X et HS partent « pour pièces » sur eBay ; chaque grade a son propre produit et ses propres photos.
- **Studio photo** (menu Atelier, ou bouton « Studio photo » sur la page Scanner du téléphone) : téléphone sur un support, ou caméra de bureau USB sur le PC. Photo de l'étiquette = la pièce est reconnue toute seule (sans Zebra) ; ensuite la photo est prise **toute seule dès que la pièce ne bouge plus** et rangée sur la pièce. Sur le téléphone, la caméra en direct demande l'adresse sécurisée (https, port suivant) : accepter une fois l'avertissement. La première image immobile, table vide, sert de « fond » (une table vide n'est jamais photographiée).
- **Studio photo, modes** : *Automatique* (une seule photo par position : une pièce immobile n'est pas reprise en boucle) ou *Manuel* (touche Espace sur le téléphone, toucher l'image, ou **Espace sur le PC** dans la page Contrôle : le téléphone prend la photo à distance). Le mode choisi est gardé.
- **Prêt à publier** (menu Vente) : les pièces en stock pas encore en ligne. En haut, celles où tout est rempli (contrôle, photo, prix, titre) : cochez puis « Relire et publier la sélection » (l'atelier d'annonces s'ouvre, rien ne part sans clic). En bas, ce qui manque à chacune.
- **Réception** : fournisseur oublié → la liste tapée est gardée, le champ Fournisseur s'affiche en rouge.
- **Photos** : la corbeille supprime tout de suite, sans question ni rechargement (la page reste au même endroit).
- **Studio photo, gros plans** : « Régler les cadres » puis dessinez au doigt les zones à zoomer (coins, logo, charnières) pour le programme *Dos* et pour *Face*. Chaque photo envoie la photo entière + un gros plan par cadre. « Enchaîner » : 1re photo = Dos, on retourne la pièce, 2e = Face, puis photos simples ; nouvelle pièce = retour à Dos. Marquez l'emplacement de la pièce au scotch sur la table.
- **Plusieurs PC (même réseau)** : Réglages → Plusieurs PC. Le PC principal garde la base ; sur l'autre PC choisissez « Poste connecté » et tapez l'adresse affichée sur le principal, puis rouvrez Stock Mac. Tout est en direct (une seule base). Chaque PC garde ses imprimantes (Paramètres) : une étiquette demandée sur un PC sort sur ses imprimantes. eBay, sauvegardes et téléphones passent par le principal. La base locale du poste connecté est conservée, mise de côté.
- **Prix suggéré** (Prêt à publier) : médiane de vos dernières ventes du même modèle, couleur et grade (sinon sans la couleur), avec le délai de vente habituel ; jamais sous le prix minimum. « Utiliser le prix suggéré » l'enregistre (rien ne part sur eBay).
- **Invendus** (Prêt à publier → Invendus) : annonces en ligne sans vente depuis 30 jours → −5 % proposé, jamais sous le plancher (le plus haut entre le prix minimum et 70 % du prix de départ). Tout est réglable sur la page. « Appliquer les baisses cochées » modifie le prix puis met à jour les annonces eBay.
- **Bilan du jour** (accueil) : prêtes à publier, sans photo, photos douteuses, invendues, ventes à expédier.
- **Photos** : alerte « photo floue ? » / « photo sombre ? » dans Prêt à publier. À l'envoi vers eBay : si la 1re photo est floue ou sombre, la meilleure passe devant ; la copie envoyée a sa luminosité et son contraste corrigés (vos fichiers ne changent pas).
- **Nom des palettes** : à la réception (« Nom de la palette », facultatif) ou sur la fiche de la palette. Le nom s'affiche partout à la place de LOT-001 (listes, fiches, recherche, étiquette) ; le code reste dans le QR et les liens.
- **Prêt à publier et photos de référence** : une petite pièce (ventilateur, trackpad…) sans photo à vous, avec une photo meifixes autorisée et compatible, est classée « prête » (badge « photo Meifixes ») ; la photo est posée à « Relire et publier ». Jamais pour l'écran, la dalle, le top case ni le clavier.
- **Suppression groupée** : Palettes → cochez les palettes → « Supprimer la sélection » ; Rangement → Mes bacs → cochez → « Supprimer la sélection ». Une fenêtre OK / Annuler, plus rien à taper (aussi pour une seule palette). Une sauvegarde est faite juste avant ; une palette avec une pièce vendue, réservée ou en ligne, ou un bac qui contient des pièces, est gardé et signalé.

### Assistant IA (menu « Assistant IA »)
On lui écrit en français : « quels trackpads ne se vendent pas ? », « ajoute une palette Foxway “Décembre” : 5 écrans A1708 gris », « passe P-00123 en grade C », « mets en ligne les annonces prêtes ».
- Il lit le stock, les ventes et les annonces (lecture seule, sans accès aux clés ni aux réglages).
- Tout ce qui modifie (palette, grade, rangement, bac, prix, publication eBay, baisses) affiche une carte **« À confirmer »** : rien n'est fait sans « OK, fais-le ». Chaque action est notée dans l'historique.
- **Mise en route** : créez un compte sur console.anthropic.com (séparé de l'abonnement Claude, payé à l'usage), ajoutez un crédit, créez une clé (API Keys) et collez-la sur la page. La clé est rangée chiffrée sur le PC.
- **Coût** : quelques centimes par question simple, 0,20 à 0,50 $ pour une grosse analyse (Wolfy fait plusieurs recherches). Le coût de chaque réponse s'affiche sous la réponse, la dépense du jour sous la zone de saisie. Une limite par jour (3 $ par défaut) se règle dans « Réglages » : elle n'est pas affichée, mais bloque les demandes au-delà.
- **Moins cher, aussi précis** : Wolfy fait calculer les totaux par la base au lieu de lire des listes entières, et ne refait pas une recherche déjà faite. Une discussion longue coûte plus cher (chaque question relit tout ce qui précède) : quand elle devient longue, Wolfy conseille « Nouvelle discussion » ; cliquez-la quand vous changez de sujet.
- **Corriger des annonces eBay** : Wolfy peut corriger **toutes** vos annonces en ligne, même celles qui ne viennent pas du logiciel : titre, prix, quantité disponible, caractéristiques, description de l'état, description. Exemple : « corrige les titres des top cases A1502 : Air → Pro ». Il affiche d'abord chaque annonce **avant → après** et attend votre « OK ». Chaque annonce est sauvegardée juste avant ; **Annonces eBay → Corrections** montre l'historique et « Annuler cette correction » remet tout comme avant (ou demandez à Wolfy d'annuler). Il ne termine ni ne supprime aucune annonce, et pas plus de 50 par demande.
- **Mode de Wolfy** (Réglages) : **Précis** par défaut, le plus fiable. **Économique** seulement si vous le choisissez : environ 2 fois moins cher, un peu moins fin sur les grosses analyses.
- Modèle utilisé : Claude Opus 5.6 (Anthropic conserve les échanges 30 jours, règle de ce modèle).

**Nom du logiciel : SNOWOLF.** L'assistant s'appelle **Wolfy**. Bouton 🎤 à côté d'« Envoyer » : on parle, le texte s'écrit dans la case (micro du navigateur, ou dictée de Windows — touches Windows + H — dans la fenêtre du logiciel), on relit, Entrée pour envoyer. Gratuit, sans clé en plus.

**Contrôle à la voix (Wolfy).** Page Contrôle → « 🎤 Wolfy mains libres » : on parle avec un casque ou un micro (« grade B, petite tache en haut à gauche, coque parfaite, suivant »). Wolfy comprend la phrase (il ne la recopie pas) : il coche le grade et les défauts, et écrit la note. Il répond à voix haute. Si quelque chose ne va pas ensemble (grade A avec une fissure, « suivant » sans grade…), il pose la question et n'enregistre pas. « Suivant » enregistre et passe à l'écran suivant, sans clic. « Annule » revient au précédent. Modèle léger (Haiku) : quelques centimes pour une série, compté dans la limite du jour. L'écoute continue marche dans Edge (http://127.0.0.1:8765/controle). Dans la fenêtre du logiciel, si le micro n'est pas accepté, dictez dans la case avec Windows + H puis Entrée.
