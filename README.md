# Tri Fichiers

Programme Windows **portable** (un seul `.exe`, rien à installer, fonctionne depuis une clé USB)
pour trier ses fichiers **un par un** : on voit le fichier en grand, on décide avec les flèches du clavier.

![Tri d'une photo](docs/captures/02_photo.png)

## Ce qu'il fait

| Touche | Bouton | Effet |
| --- | --- | --- |
| `→` | **Garder** | le fichier reste à sa place (ou est rangé dans un dossier choisi) |
| `←` | **Supprimer** | le fichier part dans la **Corbeille Windows** (récupérable) |
| `↑` ou `1` à `9` | **Ranger** | le fichier est déplacé dans un de tes **dossiers favoris** |
| `↓` | **Passer** | tu décides plus tard (reproposé à la fin) |
| `Ctrl+Z` | **Annuler** | revient sur le dernier choix, même après la Corbeille |
| `Espace` / `M` | | lecture-pause / couper le son des vidéos et musiques |
| `Entrée` | | ouvrir le fichier avec le programme habituel |
| `F2` | | **renommer** le fichier (annulable avec `Ctrl+Z`) |
| `R` | | **pivoter** une photo de travers (enregistré quand on passe à la suite) |
| molette, `+` / `−`, `0` | | **zoomer** dans une photo (glisser pour se déplacer), `0` = taille normale |

- **Aperçus** : photos (HEIC des iPhone compris), PDF, Word, textes ; les **vidéos et musiques se lancent toutes seules**.
- **Ordre des types au choix** (ex. d'abord les images, puis les vidéos…) ; sous-dossiers inclus.
- **Reprise du tri** : les fichiers déjà triés sont mémorisés (petit fichier caché
  `.trifichiers_progression.json` dans le dossier) et ne sont plus reproposés.
- **Classement automatique** des fichiers rangés dans des sous-dossiers **par année**, **par mois** ou **par type**.
- **Doublons signalés** : si le même fichier existe ailleurs dans le dossier, c'est indiqué à droite
  (« Voir la copie ») : on peut supprimer celui-ci sans rien perdre.
- **Photos ratées signalées** : « Photo floue ? » ou « Photo très sombre ».
- **Rotation sans perte** : pour les photos de téléphone, seule l'information d'orientation change
  (la qualité reste identique) ; la date du fichier est conservée.
- **Clé USB** (pas de Corbeille) : les fichiers supprimés sont mis de côté dans `_A_supprimer`,
  qu'on peut **vider en un clic** à la fin du tri.
- **Mise à jour automatique** : la nouvelle version se télécharge en arrière-plan et s'installe à la fermeture.
- **Se gère tout seul** : réglages et progression enregistrés automatiquement, déplacements vérifiés
  (copie contrôlée avant d'effacer l'original), erreurs notées dans `TriFichiers_journal.log`
  sans faire planter le programme.

## Captures d'écran

| | |
| --- | --- |
| ![Accueil](docs/captures/01_accueil.png) | ![Doublon](docs/captures/16_doublon.png) |
| ![Photo floue](docs/captures/17_photo_floue.png) | ![Photo de travers](docs/captures/18_photo_de_travers.png) |
| ![Photo pivotée](docs/captures/19_photo_pivotee.png) | ![Zoom](docs/captures/20_zoom.png) |
| ![Renommer](docs/captures/21_renommer.png) | ![Vidéo](docs/captures/05_video.png) |
| ![Musique](docs/captures/06_musique.png) | ![PDF](docs/captures/07_pdf.png) |
| ![Fin du tri](docs/captures/10_termine.png) | ![Reprise](docs/captures/13_reprise_du_tri.png) |
| ![Paramètres](docs/captures/11_parametres.png) | ![Thème clair](docs/captures/14_theme_clair.png) |

## Télécharger le .exe

- **Versions publiées** : page **Releases** du dépôt → `TriFichiers.exe`.
- **Dernière construction** : onglet **Actions** → dernier passage réussi → **Artifacts** → `TriFichiers-windows`.

Copier `TriFichiers.exe` où tu veux (bureau, clé USB…) et le lancer. On peut aussi **glisser un dossier sur
l'icône** du `.exe` pour l'ouvrir directement.

> Le programme n'est pas signé numériquement : au premier lancement, Windows SmartScreen peut afficher
> « Windows a protégé votre ordinateur ». Cliquer sur **Informations complémentaires** puis **Exécuter quand même**.

## Mise à jour automatique avec un dépôt privé

Tant que le dépôt est privé, le programme a besoin d'un jeton GitHub **en lecture seule** pour voir les
nouvelles versions. À faire une seule fois :

1. GitHub → photo de profil → **Settings** → **Developer settings** → **Personal access tokens** →
   **Fine-grained tokens** → **Generate new token**.
2. Nom : `TriFichiers mises à jour` ; **Expiration** : la plus longue possible ;
   **Repository access** : *Only select repositories* → ce dépôt ;
   **Permissions** → **Repository permissions** → **Contents** : *Read-only*. Puis **Generate token** et copier le jeton.
3. Dans ce dépôt : **Settings** → **Secrets and variables** → **Actions** → **New repository secret** :
   nom `UPDATE_TOKEN`, valeur = le jeton.

Les `.exe` construits ensuite contiennent ce jeton. Il permet seulement de **lire** ce dépôt (pas de le modifier).
Quand il expire, recommencer ces étapes : les `.exe` plus anciens devront alors être remplacés une fois à la main.
Si le dépôt devient public, rien de tout cela n'est nécessaire.

## Publier une nouvelle version

Changer le numéro dans `trifichiers/__init__.py` (`__version__`) sur la branche principale :
GitHub Actions teste, construit le `.exe` et publie la « Release » ; les programmes installés
la récupèrent tout seuls.

## Pour les développeurs

```bash
pip install -r requirements.txt pytest
python main.py                    # lancer l'application
python -m pytest                  # tests
python tools/captures.py captures # captures d'écran de démonstration
pyinstaller TriFichiers.spec      # construire le .exe (sous Windows)
```

Organisation du code (`trifichiers/`) :

| Fichier | Rôle |
| --- | --- |
| `app.py` | interface (Tkinter) |
| `session.py` | déroulement du tri : Garder / Supprimer / Ranger / Passer / Annuler |
| `actions.py` | Corbeille Windows (et restauration), déplacements sûrs |
| `scanner.py` | recherche et ordre des fichiers |
| `previews.py` | aperçus (images, PDF, Word, texte, infos audio/vidéo), photos floues ou sombres |
| `duplicates.py` | recherche des doublons (en arrière-plan) |
| `imageedit.py` | rotation des photos (sans perte quand c'est possible) |
| `media.py` | lecture vidéo / audio (FFmpeg) |
| `progress.py` | mémoire des fichiers déjà triés |
| `organize.py` | classement automatique par date ou type |
| `updater.py` | mise à jour automatique |
| `settings.py`, `logsetup.py`, `widgets.py` | réglages, journal, composants visuels |
