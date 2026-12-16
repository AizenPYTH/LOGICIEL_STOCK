# Logiciel Stock Mac — du camion au stock

Logiciel Windows (`LogicielStock.exe`) pour suivre les Mac reçus en palette et
leurs pièces détachées, avec un **téléphone Zebra** pour scanner, une
**imprimante d'étiquettes** QR code / code-barres et la **mise en vente sur
eBay** en quelques secondes.

But : retrouver l'origine de chaque pièce sans saisir deux fois la même
information. On scanne l'écran `P-000125` : le logiciel retrouve le Mac
`MAC-045`, puis la palette `LOT-001`, et le bac `BAC-ECR-01` où il est rangé.

```
LOT-001 (palette) → MAC-045 (ordinateur) → P-000125 (pièce) → BAC-ECR-01 (bac, étagère A2)
```

## Comment ça marche

```
 ┌──────────────────────────── PC Windows ────────────────────────────┐
 │  LogicielStock.exe  =  base de données + écrans du logiciel         │
 │  (ouvert dans le navigateur du PC : http://localhost:8765)          │
 └──────────────┬───────────────────────────────┬─────────────────────┘
                │ Wi-Fi                          │ USB ou réseau
   ┌────────────┴────────────┐       ┌──────────┴───────────┐
   │ Téléphone Zebra          │       │ Imprimante            │
   │ Chrome → page « Scanner »│       │ d'étiquettes          │
   └─────────────────────────┘       └──────────────────────┘
```

Il n'y a **qu'un seul logiciel, sur le PC**. Le téléphone Zebra n'a rien à
installer : il ouvre la page « Scanner » du logiciel dans Chrome, par le Wi-Fi.
Le scanner du Zebra « tape » le code lu dans cette page.

C'est **exactement le même principe qu'EBAY MANAGER** (page `/zebra` sur le
port 8787) : même réglage DataWedge, même signal « Connecté au PC » toutes les
5 secondes, même refus de tout appareil qui n'est pas du réseau local. Les deux
logiciels peuvent tourner en même temps sur le PC (ports 8787 et 8765).

## Les 5 étapes

| Étape | Le salarié | Le logiciel |
|---|---|---|
| **1. Réception** | Crée le lot, colle la liste des n° de série du fournisseur, joint les documents | Crée `LOT-001` et un `MAC-…` par n° de série ; imprime l'étiquette du lot |
| **2. Diagnostic** | Scanne le n° de série du Mac, teste, coche OK / défectueux / non testé par élément | Enregistre les résultats (bouton « Tout OK », « Enregistrer et Mac suivant ») |
| **3. Démontage** | Coche seulement les pièces gardées pour la vente (quantité, dommage éventuel) | Crée une fiche `P-…` par pièce, liée au Mac et au lot, avec la mention « testé avant démontage » |
| **4. Étiquetage** | Colle chaque étiquette **avant** de mélanger les pièces | Imprime les QR codes tout de suite après le démontage |
| **5. Bacs** | Téléphone, mode « Ranger » : scanne le bac puis les pièces | Enregistre le bac ; un bac déplacé une fois → toutes ses pièces suivent |

Une fois en stock, l'étape **Vente** (menu « Annonces eBay ») met la pièce en
ligne : titre, état, catégorie, caractéristiques et origine sont déjà remplis.
Elle est volontairement séparée du démontage : pas de recherche de prix eBay
pendant qu'on démonte.

Sur le téléphone, la page **Scanner** a 4 modes : *Rechercher* (n'importe quelle
étiquette ou n° de série), *Ranger*, *Déplacer un bac*, *Sortie (vendue)*.
Chaque action est notée dans l'historique avec le prénom de l'opérateur.

## Installation sur le PC

1. Téléchargez `LogicielStock.exe` (voir « Récupérer l'exe » plus bas) et
   placez-le dans un dossier à vous, par exemple `C:\LogicielStock\`.
2. Double-cliquez dessus. Une fenêtre noire s'ouvre (le moteur du logiciel)
   puis le navigateur affiche le tableau de bord.
   **Laissez la fenêtre noire ouverte** ; la fermer arrête le logiciel.
3. La première fois, Windows demande d'autoriser l'accès au réseau : cochez
   **Réseaux privés** et acceptez. Sans cela, le téléphone ne pourra pas se connecter.
   Si la fenêtre n'est pas apparue, ouvrez « Invite de commandes » **en
   administrateur** et lancez (commande à copier dans Paramètres → Téléphone Zebra) :
   `netsh advfirewall firewall add rule name="Logiciel Stock Zebra" dir=in action=allow protocol=TCP localport=8765`
4. Les données sont dans le dossier `donnees` créé à côté de l'exe
   (base `stock.db`, documents joints et photos des pièces). Paramètres → « Télécharger une
   sauvegarde » fait une archive complète : copiez-la régulièrement sur une clé ou un cloud.

Conseils :
- Donnez au PC une **adresse IP fixe** (réservation DHCP dans la box) : l'adresse
  du téléphone ne changera plus.
- Pour un démarrage automatique : raccourci de l'exe dans le dossier
  `shell:startup` (Win + R, tapez `shell:startup`).
- Le PC doit rester allumé pendant que le téléphone est utilisé.

## Réglage du téléphone Zebra

Tout est rappelé dans **Paramètres → Téléphone Zebra** (QR code de l'adresse,
état de la connexion, commande du pare-feu).

1. Connectez le Zebra au **même Wi-Fi** que le PC.
2. Scannez le QR code affiché sur le tableau de bord, ou ouvrez Chrome et
   tapez l'adresse indiquée, par exemple `http://192.168.1.20:8765/scan`.
   Menu ⋮ → « Ajouter à l'écran d'accueil » pour l'ouvrir d'un geste.
   En haut de la page, la pastille verte **« Connecté au PC »** confirme la
   liaison ; elle passe au rouge si le PC ne répond plus.
3. Réglez le scanner dans l'application **DataWedge** (installée sur les Zebra).
   **Si le profil d'EBAY MANAGER existe déjà** (associé à Chrome), il n'y a
   rien à faire : il marche tel quel. Sinon :
   - menu ⋮ → **Nouveau profil**, nom `Stock` ;
   - **Applications associées** → ajouter `com.android.chrome` (activité `*`) ;
   - **Entrée code-barres** : activée ; dans **Décodeurs**, vérifiez que
     **QR Code** et **Code 128** sont activés ;
   - **Sortie clavier (Keystroke output)** : activée ; dans **Mise en forme de
     base (Basic data formatting)** : activée, cochez **Envoyer la touche ENTRÉE** ;
   - **Sortie Intent** : désactivée.
4. Sur la page Scanner, appuyez sur la gâchette : le code apparaît et la fiche
   s'affiche (bip + vibration ; écran rouge et double bip en cas d'erreur).

Notes :
- Le clavier virtuel reste caché pour ne pas masquer l'écran ; le bouton ⌨
  permet de taper un code à la main.
- Si DataWedge n'envoie pas « Entrée », le logiciel valide seul après une
  courte pause (120 ms) ; un même code lu deux fois en moins de 0,8 s n'est
  compté qu'une fois (mêmes réglages qu'EBAY MANAGER). S'il manque des
  caractères, augmentez le « délai entre caractères » dans la sortie clavier
  de DataWedge.
- Bouton **Photos** sur la fiche d'une pièce scannée : l'appareil photo du
  Zebra s'ouvre, les photos sont réduites puis rangées sur la fiche de la pièce
  (elles serviront pour l'annonce eBay).
- Une douchette USB branchée sur le PC marche aussi : scannez n'importe où
  dans le logiciel, la fiche s'ouvre. Si elle est réglée en clavier QWERTY sur
  un PC AZERTY, le logiciel corrige les codes tout seul (mieux : configurez-la
  en « Français AZERTY » avec le code-barres de réglage de son manuel).

## Réglage de l'imprimante d'étiquettes

Dans **Paramètres → Imprimante d'étiquettes**, trois modes :

| Mode | Pour qui | Comment |
|---|---|---|
| **Fenêtre d'impression** (par défaut) | Toutes marques (Zebra, Brother, Dymo, TSC…) | Installez le pilote Windows de l'imprimante et réglez-y le format d'étiquette. Le logiciel ouvre la fenêtre d'impression : choisissez l'imprimante, marges « aucune », échelle 100 %. |
| **Zebra en réseau** | Zebra avec Wi-Fi ou Ethernet | Indiquez son adresse IP (imprimez sa fiche de configuration pour la lire), port 9100. L'étiquette sort sans aucune fenêtre, y compris quand on demande l'impression depuis le téléphone. |
| **Zebra en USB** | Zebra branchée au PC | Installez le pilote « ZDesigner » de Zebra, puis choisissez l'imprimante dans la liste. Envoi direct, sans fenêtre. |

Réglez ensuite le **format** : largeur × hauteur en mm (50 × 25 par défaut),
résolution (203 ou 300 dpi, écrite sur l'imprimante) et le type de code :
QR code (recommandé), Code 128 ou les deux. Cliquez sur « Imprimer une
étiquette de test ». Si l'impression est décalée, ajustez les décalages
(en points : 8 points = 1 mm à 203 dpi).

Pour des étiquettes durables sur sachets, pièces et bacs : imprimante à
**transfert thermique** avec ruban, étiquettes polyester. Testez sur les vrais
supports (sachets antistatiques, plastique des bacs) avant d'en commander beaucoup.

Ce que contient chaque étiquette :
- **Pièce** : `P-000125`, catégorie, `MAC-045 • LOT-001`, test avant démontage, précision ou modèle ;
- **Bac** : `BAC-ECR-01` et sa catégorie (pas l'emplacement : il change) ;
- **Mac** : `MAC-045`, n° de série, lot, modèle ;
- **Lot** : `LOT-001`, fournisseur, date de réception.

Le QR code contient seulement l'identifiant (`P-000125`) : n'importe quel
lecteur le lit, et toutes les informations restent dans le logiciel.

## Vendre sur eBay

### Connecter le compte (une seule fois)

Dans **Paramètres → eBay** :

1. **Identifiants de l'application** : Client ID (App ID), Client Secret
   (Cert ID) et RuName. Ce sont **les mêmes que dans EBAY MANAGER**
   (Paramètres → eBay) ; sinon, sur developer.ebay.com → *Application Keys*
   (Production). Le secret est chiffré avec la session Windows et n'est jamais réaffiché.
2. **Connecter mon compte eBay** : la page d'autorisation eBay s'ouvre ;
   connectez-vous et acceptez. eBay affiche ensuite une page (souvent vide ou
   « Vous avez accordé l'accès ») : **copiez son adresse** (Ctrl+L puis Ctrl+C)
   et revenez au logiciel. Le code est détecté tout seul dans le
   presse-papiers ; sinon collez l'adresse dans le champ et validez.
3. Le logiciel relit vos **politiques de vente** (livraison, paiement, retour)
   et votre **emplacement d'expédition**. S'il n'y en a qu'un de chaque, il
   est choisi d'office ; sinon choisissez-les. Sans emplacement, créez-le
   depuis la même page (code postal + ville suffisent).
4. Réglages des annonces : état proposé selon le test avant démontage
   (Testé OK → *Occasion*, défectueux ou non testé → *Pour pièces détachées*),
   TVA (20 % comme EBAY MANAGER, à vider si vous n'êtes pas assujetti), texte
   ajouté à chaque description.

### Mettre une pièce en vente

1. **Photos** : depuis le Zebra (scanner la pièce → *Photos*) ou depuis le
   PC sur la fiche de la pièce. La 1ʳᵉ photo est la photo principale.
2. **Annonces eBay → À mettre en vente → Préparer** (ou « Mettre en vente
   sur eBay » sur la fiche de la pièce). Tout est pré-rempli :
   - **titre** ≤ 80 caractères : « Écran complet d'origine Apple MacBook Pro
     13" 2017 A1708 - Testé OK » ;
   - **catégorie eBay.fr** adaptée (Écran → 31569 *Écrans/panneaux LCD
     portable*, Carte mère → 1244, Batterie → 14295, Clavier → 31568,
     Trackpad → 175676, SSD → 175669, RAM → 170083, Chargeur → 31510, autres
     → 168061) ; modifiable par recherche ou par numéro ;
   - **caractéristiques** obligatoires et recommandées de la catégorie
     (Marque, Type, Marque compatible, Gamme, Modèle compatible, Taille
     d'écran…) remplies depuis le modèle du Mac ;
   - **état** d'après le test avant démontage, **description** avec
     l'origine (sans le n° de série du Mac) ;
   - **prix** : celui de la dernière pièce identique (même catégorie, même
     modèle), à saisir la première fois.
3. **Publier sur eBay** : photos envoyées chez eBay, article et offre créés,
   annonce publiée (prix fixe, durée illimitée). Le numéro et le lien de
   l'annonce s'affichent ; l'historique de la pièce le note.

Le logiciel **retient** la catégorie et les caractéristiques choisies pour
chaque type de pièce : la pièce suivante est prête d'avance. Les brouillons
peuvent être publiés **par lot** (onglet *Brouillons* → cocher → « Publier la
sélection »). Une annonce en ligne peut être modifiée (republier met à jour
l'annonce existante) ou retirée.

Les appels à eBay sont les mêmes qu'EBAY MANAGER (API Inventory, Taxonomy,
photos hébergées par eBay, place de marché EBAY_FR) : EAN « Non applicable »,
jamais de MPN dans la fiche produit, reprise d'une offre déjà existante au lieu
d'un doublon.

## Récupérer l'exe

L'exe est fabriqué automatiquement par GitHub à chaque modification
(onglet **Actions** du dépôt → dernier passage de « Fabriquer
LogicielStock.exe » → en bas, **Artifacts** → `LogicielStock-windows`).
Il faut être connecté à GitHub pour le télécharger.

## Pour les développeurs

Python 3.11 ou plus récent.

```bash
pip install -r requirements.txt pytest
python lancer.py            # démarre sur http://localhost:8765
python -m pytest -q         # tests
```

Fabriquer l'exe à la main sous Windows :

```bash
pip install pyinstaller
pyinstaller --noconfirm --onefile --console --name LogicielStock --add-data "stock/templates;stock/templates" --add-data "stock/static;stock/static" --add-data "stock/schema.sql;stock" --hidden-import win32print --hidden-import win32crypt lancer.py
```

Organisation du code :

| Fichier | Rôle |
|---|---|
| `lancer.py` | Point d'entrée de l'exe : démarre le serveur et ouvre le navigateur |
| `stock/schema.sql` | Tables : lots, macs, tests, pièces, bacs, historique, photos, annonces |
| `stock/services.py` | Règles métier (création des codes, diagnostic, démontage, rangement, scans) |
| `stock/web.py` | Pages du PC et API de la page Scanner |
| `stock/web_ebay.py` | Photos, Paramètres → eBay, annonces eBay |
| `stock/zebra.py` | Réseau local uniquement, signal « Connecté au PC » du téléphone |
| `stock/ebay/` | Connexion OAuth (`compte.py`), appels eBay (`client.py`, `api.py`), annonces (`annonces.py`), secrets chiffrés (`coffre.py`) |
| `stock/icones.py` | Icônes du logiciel (SVG) |
| `stock/etiquettes.py` | Mise en page des étiquettes en ZPL (Zebra) et en HTML |
| `stock/impression.py` | Envoi à l'imprimante (réseau port 9100 ou Windows en RAW) |
| `stock/templates/`, `stock/static/` | Écrans ; polices Instrument Sans et JetBrains Mono incluses (licence OFL) pour fonctionner sans Internet |

Options de l'exe : `--port 8765` pour changer de port, `--sans-navigateur`.
Variable `STOCK_DONNEES` pour placer les données ailleurs (par ex. un dossier sauvegardé).

## Limites de ce prototype

C'est la version de test prévue par le schéma (« tester 20 pièces de plusieurs
catégories ») :
- pas de mot de passe : le logiciel n'est accessible que depuis le réseau local,
  le prénom de l'opérateur sert seulement à l'historique ;
- le PC qui lance l'exe est le seul « serveur » : il doit rester allumé ;
- l'impression ZPL directe n'a pas encore été essayée sur votre imprimante : faites
  l'étiquette de test et ajustez le format avant de lancer la production ;
- la publication eBay a été vérifiée contre un faux serveur eBay (tests
  automatiques), pas encore sur votre compte : publiez une première pièce et
  vérifiez l'annonce avant d'en lancer beaucoup ;
- un seul exemplaire par annonce (chaque pièce a son propre code et ses photos).
