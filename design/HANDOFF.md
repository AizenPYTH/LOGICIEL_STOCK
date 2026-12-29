# SNOWOLF · handoff « Nuit polaire »

Nouvelle identité et nouvelle interface, déjà appliquées au vrai code (Flask + Jinja, CSS et JS sans dépendance, hors ligne).
Déjà fusionné avec la branche `claude/stock-mac-1.1` jusqu'au commit `b39313e` (vos logos compris). Aucune route, aucun champ `name`, aucun formulaire n'a changé.

Maquettes : https://claude.ai/artifact/N6SyTRHhuF3uKu5TCAAJEd (privé, compte de LUO)

## À faire par Claude Code

1. Fusionner la branche `design/nuit-polaire` dans `claude/stock-mac-1.1`. Si cette branche a avancé depuis `b39313e`, garder la logique nouvelle et l’apparence d’ici.
2. Lancer `python -m pytest -q` (472 tests passent sur cette version).
3. Ouvrir le logiciel en `--demo`, en clair et en sombre, puis dans la fenêtre WebView2 sous Windows : ce dernier point n'a pas pu être vérifié ici.
4. Un push sur `claude/**` fabrique et publie un `.exe`. Ne fusionner que lorsque LUO est prêt à le recevoir.

## Fichiers

| Fichier | Rôle |
|---|---|
| `stock/static/tokens.css` | Toutes les variables : couleurs claires et sombres, typographie, espacements, rayons, ombres, durées, courbes |
| `stock/static/snowolf.css` | Apparence et mouvement. Se charge après `style.css` |
| `stock/static/style.css`, `scan.css` | Fichiers d'origine, couleurs en dur remplacées par des variables |
| `stock/static/snowolf.js` | Thème, compteurs, scan réussi, intro. Environ 60 lignes |
| `stock/templates/_tete.html` | Thème posé avant l'affichage, et les trois feuilles de style. Inclus par `base`, `scan`, `studio` |
| `stock/templates/_logo.html`, `_wolfy_tete.html` | Logo du logiciel, présence de Wolfy |
| `stock/static/polices/` | Mona Sans et JetBrains Mono (woff2, licence OFL), `chiffres-tabulaires.woff2` pour les colonnes de prix |
| `stock/icones.py` | Trait passé de 2 à 1,7 px ; ajouts : `micro`, `soleil`, `lune`, `flocon`, `pedale` |
| `stock/static/img/` | Logos SNOWOLF et Wolfy, fournis par LUO |
| `design/icones/` | Les icônes en SVG séparés |
| `design/composants.html` | Tous les composants et leurs états, à ouvrir dans un navigateur |

## Logos

Les logos de `stock/static/img/` sont utilisés tels quels :

- `snowolf.png` : menu (34 px), scanner et studio (34 px), intro (120 px), via `_logo.html`.
- `wolfy.png` : accueil (76 px), bulles (38 px), bandeau mains libres (26 px). Un disque clair est posé derrière : le PNG est en partie transparent et grisait sur fond sombre.
- `wolfy_ecoute.png` : quand Wolfy écoute ou réfléchit, avec une onde ou une respiration.

L'intro du commit `b39313e` (dans le menu) est remplacée par une intro plein écran avec le même logo, une fois par lancement, dans la fenêtre du logiciel. Les classes `ia-wolfy-ecoute` et `ia-wolfy-pense` sont gardées.

## Règles

1. **Le bleu glacier (accordé au bleu du logo) signale ce qui est vivant** : focus, sélection, micro, scan. Jamais de décor.
2. **Une seule action pleine par écran** (`.primaire`). Dans une barre collante, seule la dernière reste pleine : c'est automatique.
3. **Aucune couleur en dur** : toujours une variable de `tokens.css`, sinon le thème sombre casse.
4. **Les codes** (P-000245, R-01, A1932) en `.code` ; les noms de palettes en `.nom-palette`.
5. **Les grades** suivent la pureté de la glace : A plein, B franc, C pâle ; D ambre ; N, E, X et HS rouges.
6. Une seule adresse par texte : Wolfy tutoie, le reste du logiciel vouvoie.

## Accueil

`accueil.html` s'ouvre sur Wolfy : « Bonjour {opérateur} » (LUO si le champ Opérateur est vide), puis un récap avec des liens.
Le récap est calculé par le logiciel (`stats`, `nav`, `/api/bilan-matin`) : instantané, hors ligne, sans dépense d'IA.
Seule une question posée part chez l'IA : le champ ouvre `/assistant?demande=…` (envoi automatique), le micro ouvre `/assistant?micro=1` (écoute automatique). Le traitement est à la fin de `assistant.js`.

## Composants : dimensions et états

| Composant | Normal | Survol | Actif | Focus clavier | Désactivé | Chargement |
|---|---|---|---|---|---|---|
| Bouton primaire | 40 px, rayon 9, `--action` | `--action-survol` | échelle 0,985 en 90 ms | contour 2 px `--accent` + halo 5 px | `--fond-2`, `--tres-doux` | `.en-cours` + `.roue`, opacité 0,8 |
| Bouton secondaire | `--surface`, trait `--bord-fort` | `--survol`, trait `--tres-doux` | idem | idem | idem | idem |
| Bouton discret | transparent | `--fond-2` | idem | idem | idem | idem |
| Bouton danger | texte `--danger`, trait `--danger-bord` | `--danger-doux` | idem | idem | idem | idem |
| Champ, liste | 40 px, rayon 8 | trait `--tres-doux` | | trait `--accent` + halo 4 px | `--fond-2` sans trait | |
| Grade (contrôle) | 46 px, 104 px min. | `--survol` | couleur du grade, tamponnage 150 ms | contour 2 px | | |
| Défaut | 40 px, rayon 10 | trait `--accent-bord` | `--attention-doux`, trait vif | contour 2 px | | |
| Ligne de tableau | 44 px (une ligne) | `--survol` sans délai | `.selection` : `--accent-doux` | | | `.squelette` |
| Lien du menu | 33 px | surface à 45 % | surface pleine, icône glacier | contour 2 px | | |

HTML de référence :

```html
<button type="submit" class="primaire">Enregistrer <kbd>Entrée</kbd></button>
<button type="button" class="secondaire">Imprimer</button>
<span class="segmente grand"><label><input type="radio" name="grade" value="A"><span>Grade A</span></label></span>
<label class="puce-defaut"><input type="checkbox" name="defaut" value="pixel"><span>Pixel mort</span></label>
<span class="grade B">B</span> <span class="badge ok">En ligne</span>
<div class="message ok" role="status">P-900144 contrôlée.</div>
<i class="squelette" style="height:13px;width:80%"></i>
<span class="wolfy-presence grande ecoute"></span> <!-- ou : reflechit -->
```

## Mouvement

| Quoi | Durée | Courbe | Où |
|---|---|---|---|
| Changement de page | 200 ms (sortie 90 ms) | `--c-sortie` | `@view-transition` ; menu et barre fixes |
| Liste en cascade | 150 ms, 20 ms d'écart, 7 lignes au plus | `--c-sortie` | `.a-faire`, `.tableau`, `.grille-modeles` |
| Survol, sélection | 150 ms | `--c-standard` | partout |
| Appui | 90 ms | `--c-standard` | boutons |
| Menu, message, section | 220 ms | `--c-sortie` | `poser`, `deplier` |
| Validation réussie | 300 ms | `--c-ressort` | `.message.ok` |
| Compteurs | 300 ms | décélération | `window.compter(element, valeur)` |
| Scan réussi | 300 ms | `--c-standard` | `window.scanReussi(champ)` ; seul sur `.statut-scan.ok` |
| Micro qui écoute | 1,5 s en boucle | `--c-standard` | `.ia-ecoute` |
| Wolfy réfléchit | 1,1 s en boucle | aller-retour | `.wolfy-presence.reflechit` |
| Obturateur du studio | 220 ms | linéaire | `.obturateur` |
| Intro | 1,2 s | `--c-sortie` | une fois par lancement, fenêtre WebView2 seulement ; clic ou touche pour passer |

`prefers-reduced-motion` coupe tout. Le préchargement des pages du menu au survol (`speculationrules`) rend la navigation quasi instantanée.

## Vérifié

- 4 818 champs, boutons, liens et formulaires comparés sur 56 pages avant et après : aucun manquant.
- 45 couples de couleurs par thème : tous au-dessus de 4,5:1 (AA).
- Les 472 tests du projet passent.

Non vérifié ici : le rendu dans WebView2 sous Windows, la caméra et la douchette réelles.

## Pages

### Accueil et Wolfy

| Page | Modèle | Structure | Composants | Animations propres |
|---|---|---|---|---|
| Aujourd'hui | `accueil` | panneau Wolfy pleine largeur (récap + bilan 420 px), puis deux colonnes | accueil Wolfy, tableau, liste d’actions, section repliable, journal | cascade, dépliage 220 ms, cascade du récap 300 ms, compteurs 300 ms |
| Palette de commandes (Ctrl+K) | `base (app.js)` | deux colonnes (contenu + 420 px) | accueil Wolfy, tableau, liste d’actions, section repliable, fenêtre, palette de commandes, journal | cascade, dépliage 220 ms, cascade du récap 300 ms, compteurs 300 ms, ouverture 160 ms, ouverture 150 ms |
| Wolfy (assistant IA) | `assistant` | une colonne | saisie Wolfy, carte OK / Annuler, tableau | cascade, onde du micro, respiration |
| Wolfy écoute | `assistant` | une colonne | saisie Wolfy, tableau | cascade, onde du micro, respiration |

### Palettes

| Page | Modèle | Structure | Composants | Animations propres |
|---|---|---|---|---|
| Palettes (liste) | `lots` | une colonne | tableau, section repliable | cascade, dépliage 220 ms |
| Fiche palette | `lot` | une colonne | parcours guidé, chiffres clés, tableau, zone de dépôt, section repliable, journal | cascade, dépliage 220 ms |
| Réception d’une palette | `reception` | une colonne | tableau, sélecteur segmenté, zone de dépôt, section repliable, encart | cascade, dépliage 220 ms |
| Import de facture PDF | `import` | une colonne | chiffres clés, tableau, barre d’action collante | cascade |
| Ajouter des pièces à une palette | `lot_pieces` | une colonne | tableau | cascade |
| Fiche fournisseur | `fournisseur` | deux colonnes (contenu + 420 px) | compteurs, tableau | cascade |

### MacBook

| Page | Modèle | Structure | Composants | Animations propres |
|---|---|---|---|---|
| MacBook (liste) | `macs` | une colonne | filtres, puces de filtre, tableau | cascade |
| Fiche MacBook | `mac` | une colonne | parcours guidé, chiffres clés, tableau, galerie, section repliable, journal | cascade, dépliage 220 ms |
| Identification des Mac | `identifier_macs` | une colonne | tableau | cascade |
| Diagnostic (file) | `diagnostic + file_macs` | deux colonnes (contenu + 420 px) | tableau, section repliable | cascade, dépliage 220 ms |
| Diagnostic d’un Mac | `diagnostic` | deux colonnes (contenu + 420 px) | sélecteur segmenté, section repliable, encart, barre d’action collante | dépliage 220 ms |
| Démontage (file) | `file_macs` | deux colonnes (contenu + 420 px) | tableau, section repliable, encart | cascade, dépliage 220 ms |
| Démontage individuel | `demontage` | une colonne | sélecteur segmenté, arbre des pièces, encart, barre d’action collante | changement de page |
| Démontage en série | `demontage_masse` | deux colonnes (contenu + 420 px) | compteurs, tableau, barre d’action collante | cascade |

### Contrôle et studio

| Page | Modèle | Structure | Composants | Animations propres |
|---|---|---|---|---|
| Contrôle des écrans | `controle` | formulaire + photos 372 px, puis file à droite 420 px | bandeau mains libres, tableau, sélecteur de grade, sélecteur segmenté, pastilles de défaut, galerie, section repliable, barre d’action collante | cascade, dépliage 220 ms, onde du micro, tamponnage 150 ms |
| Contrôle des top cases | `controle` | formulaire + photos 372 px, puis file à droite 420 px | bandeau mains libres, tableau, sélecteur de grade, sélecteur segmenté, pastilles de défaut, galerie, section repliable, barre d’action collante | cascade, dépliage 220 ms, onde du micro, tamponnage 150 ms |
| Studio photo (PC) | `studio` | scène à gauche, commandes 440 px à droite | sélecteur segmenté, scène caméra | obturateur 220 ms, vignette tamponnée 300 ms |

### Stock et photos

| Page | Modèle | Structure | Composants | Animations propres |
|---|---|---|---|---|
| Scanner / chercher (PC) | `recherche_produit` | une colonne | carte | changement de page |
| Pièces (produits) | `produits` | une colonne | chiffres clés, filtres, tableau, barre d’action collante | cascade |
| Pièces une par une | `pieces` | une colonne | filtres, puces de filtre, tableau | cascade |
| Fiche pièce | `piece` | deux colonnes (contenu + 420 px) | tableau, galerie, chaîne de traçabilité, section repliable, journal | cascade, dépliage 220 ms |
| Fiche produit | `produit` | deux colonnes (contenu + 420 px) | tableau, galerie, section repliable, journal | cascade, dépliage 220 ms |
| Bibliothèque de photos | `bibliotheque` | une colonne | chiffres clés, filtres, section repliable, encart, tuiles de modèles | dépliage 220 ms |
| Bibliothèque : un modèle | `bibliotheque_modele` | une colonne | carte | changement de page |
| Photothèque | `phototheque` | deux colonnes (contenu + 420 px) | état vide | changement de page |
| Photos manquantes | `photos_manquantes` | une colonne | compteurs, tableau | cascade |

### Rangement

| Page | Modèle | Structure | Composants | Animations propres |
|---|---|---|---|---|
| Rangement | `rangement` | une colonne | tableau, section repliable | cascade, dépliage 220 ms |
| Bacs (liste) | `bacs` | deux colonnes (contenu + 420 px) | tableau, section repliable | cascade, dépliage 220 ms |
| Fiche bac | `bac` | deux colonnes (contenu + 420 px) | tableau, section repliable, journal | cascade, dépliage 220 ms |
| Nouveaux bacs | `bacs_nouveaux` | une colonne | carte | changement de page |

### Vente

| Page | Modèle | Structure | Composants | Animations propres |
|---|---|---|---|---|
| Prêt à publier | `pret_a_publier` | une colonne | tableau | cascade |
| Annonces eBay | `ebay_annonces` | une colonne | onglets, tableau, encart, barre d’action collante | cascade |
| Fiche annonce | `produit_ebay` | deux colonnes (contenu + 420 px) | galerie, encart | changement de page |
| Aperçu d’une annonce | `ebay_apercu` | une colonne | encart | changement de page |
| Revue des annonces | `ebay_revue` | une colonne | chiffres clés, puces de filtre, tableau, galerie, section repliable, encart, barre d’action collante | cascade, dépliage 220 ms |
| Fiches commerciales | `ebay_fiches` | une colonne | tableau | cascade |
| Ventes | `ventes` | une colonne | onglets, tableau | cascade |
| Contrôle à l’expédition | `vente_controle` | une colonne | état vide | changement de page |
| Baisses de prix proposées | `baisses_prix` | une colonne | tableau | cascade |
| Rentabilité des palettes | `rentabilite` | une colonne | compteurs, onglets, tableau, section repliable, encart | cascade, dépliage 220 ms |

### Réglages et système

| Page | Modèle | Structure | Composants | Animations propres |
|---|---|---|---|---|
| Base Apple | `apple` | deux colonnes (contenu + 420 px) | compteurs, filtres, puces de filtre, tableau, section repliable | cascade, dépliage 220 ms |
| Modèle Apple | `apple_modele` | deux colonnes (contenu + 420 px) | tableau | cascade |
| Paramètres : imprimante | `parametres` | deux colonnes (contenu + 420 px) | onglets, sélecteur segmenté, section repliable, encart | dépliage 220 ms |
| File d’impression | `impressions` | une colonne | compteurs, onglets, puces de filtre, état vide, encart | changement de page |
| Paramètres : téléphone Zebra | `parametres_zebra` | une colonne | onglets, section repliable, journal | dépliage 220 ms |
| Paramètres : eBay | `parametres_ebay` | une colonne | onglets, section repliable | dépliage 220 ms |
| Paramètres : pièces et données | `parametres_donnees` | deux colonnes (contenu + 420 px) | onglets, tableau, section repliable | cascade, dépliage 220 ms |
| Paramètres : sauvegardes | `parametres_sauvegardes` | deux colonnes (contenu + 420 px) | compteurs, onglets, tableau, section repliable, état vide, journal | cascade, dépliage 220 ms |
| Historique | `historique` | une colonne | tableau | cascade |
| Plusieurs PC | `poste` | une colonne | carte | changement de page |
| Mise à jour | `mise_a_jour` | une colonne | chiffres clés, onglets, section repliable, encart | dépliage 220 ms |
| Étiquettes à imprimer | `etiquettes` | une colonne | carte | changement de page |
| Page introuvable | `introuvable` | une colonne | état vide | changement de page |
| Page d’erreur | `erreur` | une colonne | état vide | changement de page |
| Fenêtre de confirmation | `base (app.js)` | une colonne | tableau, section repliable, fenêtre | cascade, dépliage 220 ms, ouverture 150 ms |

### Téléphone

| Page | Modèle | Structure | Composants | Animations propres |
|---|---|---|---|---|
| Scanner (téléphone) | `scan` | une colonne, 390 px, champ de scan collant | chaîne de traçabilité, fiche de scan, modes de scan | coche tamponnée 300 ms, éclair du champ |
| Scanner prêt (téléphone) | `scan` | une colonne, 390 px, champ de scan collant | modes de scan | changement de page |
| Studio photo (téléphone) | `studio` | une colonne, 390 px | sélecteur segmenté, scène caméra | obturateur 220 ms, vignette tamponnée 300 ms |

