# SNOWOLF sur iPhone

L'appli se connecte toute seule au logiciel SNOWOLF du PC, **sur le même Wi-Fi** (pas besoin de taper 192.168…).

| Onglet | Ce qu'il fait |
|---|---|
| Aujourd'hui | La page d'accueil du logiciel |
| Wolfy | L'assistant, avec le micro de l'iPhone (ou des AirPods) |
| Scanner | La caméra lit les étiquettes : Chercher, Ranger (bac puis pièces), Préparer une vente, Sortie |
| Studio | iPhone sur support : photo de l'étiquette → pièce reconnue → photos suivantes rangées dessus. Espace ou pédale sur le PC = déclencheur |
| Contrôle | Le contrôle des écrans, à la voix (« grade B, petite tache en haut à gauche, suivant ») |
| Réglages | Votre prénom (écrit dans l'historique), changer de PC, autres pages |

Les pages viennent du PC : quand le logiciel est mis à jour, l'appli l'est aussi (pas besoin de renvoyer l'appli sur TestFlight).

## Envoyer sur TestFlight (une fois, depuis un Mac ou un PC)

1. Mettre votre identifiant d'appli dans `app.json` → `ios.bundleIdentifier` (aujourd'hui `com.snowolf.stock`).
2. Dans ce dossier :

```bash
npm install
```

```bash
npx eas-cli@latest build -p ios --profile production --auto-submit
```

EAS demande votre compte Apple, crée les certificats et envoie le build sur App Store Connect. Il apparaît dans TestFlight environ 15 minutes plus tard.

## Limites

- Wi-Fi de l'atelier uniquement. En 4G, il faudra plus tard un relais internet.
- Sur le PC, le pare-feu Windows doit autoriser SNOWOLF sur le réseau privé (déjà demandé au premier lancement).
