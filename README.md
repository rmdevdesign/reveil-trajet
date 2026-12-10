# Réveil trajet (Antony vers Suresnes, sans péage)

Page web mobile qui donne, pour une heure d'arrivée choisie entre 7h30 et 9h00,
l'heure de départ et l'heure de réveil (départ moins 40 min), à partir des prévisions de trafic TomTom.

## Fonctionnement

- `scripts/collect.py` interroge l'API Routes de Google (ou TomTom en secours) (option "éviter les péages") pour chaque départ
  de 06:00 à 08:50, toutes les 10 min, sur les 5 prochains jours ouvrés.
  TomTom combine l'historique du trafic propre à chaque jour et chaque heure avec le trafic en temps réel.
- Le robot GitHub (`.github/workflows/collect.yml`) le lance une fois par jour, vers 20h (dimanche à jeudi),
  et enregistre le résultat dans `data/predictions.json` (et l'historique dans `data/history.json`).
- `index.html` lit ce fichier et calcule la dernière heure de départ qui arrive à temps
  (avec une interpolation entre les créneaux), puis le réveil.

## Clé TomTom (gratuite)

1. Créer un compte sur https://developer.tomtom.com et copier la clé API (offre gratuite : 2 500 requêtes/jour,
   une collecte en utilise environ 90).
2. Dans le dépôt : Settings > Secrets and variables > Actions > New repository secret,
   nom `TOMTOM_KEY`, valeur = la clé.
3. Onglet Actions > "Prévisions trafic" > "Run workflow" pour une première collecte
   (remplace les données de démonstration).

En local : `TOMTOM_KEY=xxx python3 scripts/collect.py`.

## Clé Google (prioritaire si présente)

Si le secret `GOOGLE_MAPS_KEY` existe, la collecte utilise Google Routes (mode trafic) au lieu de TomTom.
Créer un projet sur https://console.cloud.google.com, activer "Routes API", créer une clé API
restreinte à cette API, et limiter le quota (APIs & Services > Routes API > Quotas) à environ 200 requêtes/jour
pour ne jamais dépasser l'offre gratuite. Supprimer le secret pour revenir à TomTom.

## Réglages

- `config.json` : adresses, plage horaire, pas de 10 min, nombre de jours.
- Dans la page : temps de préparation (40 min par défaut) et marge de sécurité (5 min).
