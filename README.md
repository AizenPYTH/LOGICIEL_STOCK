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
3. [Les 12 sections du logiciel](#les-12-sections-du-logiciel)
4. [Le parcours d'une palette, pas à pas](#le-parcours-dune-palette-pas-à-pas)
5. [Imprimante DYMO LabelWriter 450 Twin Turbo](#imprimante-dymo-labelwriter-450-twin-turbo)
6. [Téléphone Zebra](#téléphone-zebra)
7. [eBay : connexion, annonces en masse, ventes](#ebay--connexion-annonces-en-masse-ventes)
8. [Mise à jour depuis la version 0.3](#mise-à-jour-depuis-la-version-03)
9. [Ce qui a été vérifié, ce qui reste à essayer chez vous](#ce-qui-a-été-vérifié-ce-qui-reste-à-essayer-chez-vous)
10. [Récupérer l'exe](#récupérer-lexe)
11. [Pour les développeurs](#pour-les-développeurs)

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
   documents des palettes, photos). **Paramètres → Données → Télécharger une
   sauvegarde** fait une archive complète : copiez-la régulièrement ailleurs.

Conseils : adresse IP fixe pour le PC (réservation dans la box), raccourci de
l'exe dans `shell:startup` pour un démarrage automatique.

## Les 12 sections du logiciel

| Section | À quoi elle sert |
|---|---|
| **Tableau de bord** | Où en est l'atelier : Mac à tester, à démonter, pièces à ranger, annonces, ventes à préparer, état de l'imprimante |
| **Réception des palettes** | Nouvelle palette : fournisseur, date, prix d'achat, documents, liste des Mac (texte, Excel, CSV, PDF) |
| **Fournisseurs et lots** | Toutes les palettes, par fournisseur, avec ce qu'elles ont rapporté |
| **MacBook** | Tous les Mac : référence, année, couleur, configuration, état d'avancement |
| **Diagnostics** | Les Mac à tester et le diagnostic point par point |
| **Démontage** | Démontage d'un Mac ou de plusieurs à la fois, guidé par la nomenclature du modèle |
| **Produits récupérés** | Les pièces regroupées en produits commerciaux (une annonce par produit) et chaque pièce physique |
| **Stock et rangement** | Bacs, emplacements, zones ; pièces à ranger |
| **Annonces eBay** | Préparer, relire, publier en masse ; annonces en ligne ; quantités |
| **Ventes eBay** | Commandes à préparer, pièces réservées et leur emplacement |
| **Base de données Apple** | Modèles, années, couleurs, processeurs, RAM, SSD, cartes mères — modifiable sans code |
| **Paramètres** | Imprimante DYMO, téléphone Zebra, eBay, sauvegardes, file d'impression |

Partout : la **recherche** en haut (n'importe quel code, n° de série, référence),
et une douchette USB branchée au PC ouvre directement la fiche scannée.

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

**Diagnostics → choisir un Mac** (ou scanner son n° de série). Pour chaque point
— Écran, Carte mère, Clavier, Trackpad, Batterie, Ventilateur, Haut-parleurs,
Webcam, Wi-Fi / Bluetooth, Connecteurs internes / nappes, Ports, Stockage, et
selon le modèle Touch Bar, Touch ID, Microphone — choisissez **Fonctionnel /
Défectueux / Absent / Non testé**, avec un commentaire et des photos si besoin.
Précisez aussi l'année, la couleur, le processeur, la RAM et le SSD : les listes
ne proposent que ce qui existe pour ce modèle.

« Tout fonctionnel » remplit les points pas encore notés. « Enregistrer et Mac
suivant » enchaîne. **Le diagnostic est repris au démontage** : une pièce
défectueuse n'est jamais proposée à la vente.

### 4. Démontage

**Démontage → choisir un Mac.** La liste des pièces est celle **du modèle**
(un A1466 n'a pas de Touch Bar). Pour chaque pièce, décidez :

| Décision | Effet |
|---|---|
| **Vendre séparément** | une pièce `P-…` est créée, en stock, étiquette imprimée |
| **Reste dans l'ensemble** | la pièce reste dans son ensemble (ex. clavier dans le top case) : elle a sa fiche, mais **ne peut pas être vendue à part** tant qu'elle n'en est pas sortie (pas de double vente) |
| **Garder (usage interne)** | en stock pour l'atelier, jamais mise en vente |
| **Inutilisable** / **Non récupérée** / **Absente** | pas de pièce créée |

Les **ensembles** (écran complet, top case, carte mère) peuvent être vendus entiers
ou en pièces : si l'ensemble n'est pas gardé entier, ses composants passent
automatiquement en « vendre séparément » (ou « non récupérée » pour les petites
pièces sans valeur). Les pièces notées défectueuses au diagnostic sont
proposées en « non récupérée » et grade HS.

Pour chaque pièce : **grade** A / B / C / HS et **origine** : Original Apple,
Compatible, Reconditionné, Origine inconnue (par défaut). « Original Apple »
**demande une preuve écrite** (Mac jamais ouvert, vis et étiquettes d'origine,
numéro Apple sur la pièce…) ; sans preuve, la mention est refusée. La preuve est
gardée sur la fiche avec le nom de l'opérateur et la date.

**Valider** : les pièces sont créées et **leurs étiquettes sortent aussitôt de la
DYMO**, sans fenêtre. Relancer un démontage met les pièces à jour sans jamais les
dupliquer ; une pièce vendue ou réservée ne peut pas être retirée.

Astuce : **Enregistrer comme gabarit** garde vos décisions pour les réappliquer
d'un clic au Mac suivant du même modèle.

### 5. Démontage en masse (« Appliquer à 19 autres Mac »)

Sur la page de démontage d'un Mac, **Valider et appliquer à d'autres Mac** propose les Mac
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

### 8. Stock et rangement

Créez les bacs (`BAC-ECR-01`…) avec leur emplacement et leur zone. Au Zebra,
mode **Ranger** : scannez le bac, puis les pièces. Mode **Déplacer** : un bac
déplacé emmène toutes ses pièces. L'emplacement s'affiche à chaque scan.

## Imprimante DYMO LabelWriter 450 Twin Turbo

### Installation

1. Installez le **pilote officiel DYMO pour Windows** : *DYMO Connect for Desktop*
   ou *DYMO Label Software 8.7*, depuis le site de DYMO. Les deux installent le
   pilote de la 450 Twin Turbo.
2. Branchez la DYMO en **USB** et allumez-la. Dans Windows → *Imprimantes et
   scanners*, elle apparaît sous le nom « DYMO LabelWriter 450 Twin Turbo ».
3. Chargez vos rouleaux, par exemple les étiquettes de pièces à gauche et les
   étiquettes de bacs / Mac / palettes à droite.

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

## Téléphone Zebra

Tout est rappelé dans **Paramètres → Téléphone Zebra** (QR code de l'adresse,
état de la connexion, commande du pare-feu).

1. Connectez le Zebra au **même Wi-Fi** que le PC.
2. Scannez le QR code du tableau de bord, ou ouvrez Chrome à l'adresse indiquée
   (par exemple `http://192.168.1.20:8765/scan`). Menu ⋮ → « Ajouter à l'écran
   d'accueil ». La pastille **« Connecté au PC »** confirme la liaison.
3. **DataWedge** : si le profil d'EBAY MANAGER existe déjà (associé à Chrome), il
   marche tel quel. Sinon : nouveau profil `Stock` ; application associée
   `com.android.chrome` (activité `*`) ; décodeurs **QR Code** et **Code 128**
   activés ; **sortie clavier** activée avec **Envoyer la touche ENTRÉE** ;
   sortie Intent désactivée.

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
   (ou depuis **Produits récupérés** → **Préparer les annonces**).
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
3. **Revue** : toutes les annonces préparées sur une page. Corrigez titres (compteur
   de caractères), prix, état, catégorie ; ce qui bloque est signalé (photo
   manquante, prix vide, titre trop long, ORIGINAL sans preuve…).
4. **Publier la sélection** : la publication se fait en arrière-plan avec une
   barre de progression ; vous pouvez continuer à travailler. Les annonces
   refusées par eBay passent dans l'onglet *Erreurs* avec le message d'eBay.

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

Les annonces faites avant le logiciel (EBAY MANAGER, site eBay) sont visibles
dans l'onglet *Sur eBay* ; celles par pièce de la version 0.3 continuent de
fonctionner (onglet *Pièces*).

## Mise à jour depuis la version 0.3

Remplacez simplement l'exe et relancez-le dans le même dossier. Au premier
démarrage :

- une **copie complète de l'ancienne base** est faite à côté d'elle
  (`donnees\stock-avant-v2-AAAAMMJJ-HHMMSS.db`) avant toute modification ;
- la base est mise à jour **sans perte** : palettes, Mac, pièces, bacs, emplacements,
  historique, photos, annonces, ventes eBay et réglages sont conservés ; les tests
  de l'ancien diagnostic sont recopiés dans le nouveau diagnostic détaillé ;
- les anciennes pièces gardent leur code et leur QR. Comme leur grade (et souvent
  la référence de leur Mac) n'étaient pas notés, elles sont **« à compléter »** :
  indiquez la référence sur la fiche du Mac et le grade sur la fiche de la pièce,
  elle rejoint alors son produit ;
- l'imprimante déjà réglée (Zebra) reste choisie ; passez en mode DYMO dans
  Paramètres quand la DYMO est installée.

## Ce qui a été vérifié, ce qui reste à essayer chez vous

**Vérifié automatiquement** (à chaque modification, sur GitHub) :

- 138 tests : réception (texte, Excel, CSV, PDF, contrôles de couleur, doublons),
  diagnostic, démontage, ensembles, preuve d'origine, démontage en masse,
  regroupement, annonces par produit, quantités, réservation, préparation au
  Zebra, annulation, file d'impression (doublons, rouleaux, erreurs, relance,
  imprimante absente), migration d'une vraie base 0.3 ;
- un parcours complet sur une base neuve (palette de 6 Mac → 61 pièces →
  8 produits → 8 annonces → vente → colis préparé au Zebra) ;
- l'exe Windows est fabriqué, démarré, toutes les pages s'ouvrent, la fenêtre
  WebView2 s'ouvre ;
- **l'impression Windows depuis l'exe** : le serveur de fabrication n'a pas de
  DYMO ; l'exe y imprime réellement par le pilote Windows, sans aucune fenêtre et
  avec exactement le même code que pour la DYMO : directement vers « Microsoft
  Print to PDF », puis par **la file d'impression complète en mode DYMO** (une
  imprimante « DYMO » d'essai qui écrit dans un fichier) : vérification de
  l'imprimante, envoi sur le rouleau gauche puis droit, suivi du travail dans la
  file Windows jusqu'au statut « imprimée ».

**À essayer sur votre matériel et votre compte** (impossible sans eux) :

- **DYMO 450 Twin Turbo** : étiquette de test sur chaque rouleau ; vérifier que
  le rouleau gauche / droit est le bon, le format, la taille du QR, la lecture au
  Zebra ; débrancher la DYMO pendant qu'une étiquette attend, la rebrancher ;
- **eBay** : publier d'abord 2 ou 3 annonces et les vérifier sur eBay (catégorie,
  caractéristiques, photos, quantité), puis une série ; contrôler la quantité
  après une vente et les premières ventes dans « Ventes eBay ». Les appels eBay
  ont été vérifiés contre un faux serveur qui reproduit l'API, pas contre eBay ;
- **base Apple** : jetez un œil aux modèles que vous traitez le plus (couleurs,
  années) et corrigez-les dans « Base de données Apple » si besoin ;
- **Zebra** : scanner une étiquette DYMO, les modes Ranger et Commande.

## Récupérer l'exe

L'exe est fabriqué automatiquement par GitHub à chaque modification (onglet
**Actions** du dépôt → dernier passage de « Fabriquer LogicielStock.exe » → en
bas, **Artifacts** → `LogicielStock-windows`). Il faut être connecté à GitHub.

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
| `stock/web.py`, `stock/web_atelier.py`, `stock/web_ebay.py` | Pages du PC et API du Zebra |
| `stock/ebay/` | OAuth, appels eBay, annonces par pièce et par produit (`produits_ebay.py`), synchronisation, reprise d'EBAY MANAGER |
| `stock/templates/`, `stock/static/` | Écrans ; polices incluses (licence OFL), fonctionne sans Internet |

Options de l'exe : `--port 8765`, `--navigateur`, `--serveur` (sans fenêtre).
Sans console, les messages vont dans `donnees\journal.txt`. Variable
`STOCK_DONNEES` pour placer les données ailleurs.
