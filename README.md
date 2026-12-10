# Réveil trajet (Antony vers Suresnes, sans péage)

Page web mobile qui donne, pour une heure d'arrivée choisie entre 7h30 et 9h00,
l'heure de départ et l'heure de réveil (départ moins 40 min), à partir des prévisions Waze.

## Fonctionnement

- `scripts/collect.py` interroge Waze (option "éviter les péages") pour chaque départ
  de 06:00 à 08:50, toutes les 10 min, sur les 5 prochains jours ouvrés.
  Waze utilise ses prévisions de trafic propres à chaque jour et à chaque heure.
- Le robot GitHub (`.github/workflows/collect.yml`) le lance vers 5h15, 13h40 et 20h10
  et enregistre le résultat dans `data/predictions.json` (et l'historique dans `data/history.json`).
- `index.html` lit ce fichier et calcule la dernière heure de départ qui arrive à temps
  (avec une interpolation entre les créneaux), puis le réveil.

## Mise en ligne (10 min)

1. Créer un dépôt public sur GitHub (ex. `reveil-trajet`) et y envoyer tous les fichiers
   (bouton "Add file > Upload files", en gardant le dossier `.github`).
2. Settings > Actions > General > Workflow permissions : cocher "Read and write permissions".
3. Onglet Actions > "Prévisions Waze" > "Run workflow" pour une première collecte
   (remplace les données de démonstration).
4. Settings > Pages > Source "Deploy from a branch", branche `main`, dossier `/ (root)`.
5. La page est sur `https://<pseudo>.github.io/reveil-trajet/`. Sur le téléphone :
   Partager > "Sur l'écran d'accueil".

## Réglages

- `config.json` : adresses, plage horaire, pas de 10 min, nombre de jours.
- Dans la page : temps de préparation (40 min par défaut) et marge de sécurité (5 min).

## Si Waze refuse le robot

Waze n'a pas d'API officielle : ce script utilise celle de son site. Si l'action échoue
(erreur 403 dans les journaux), lancer le même script depuis un ordinateur personnel :
`python3 scripts/collect.py` puis `git commit` et `git push` des fichiers de `data/`.
