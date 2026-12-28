# Tri Fichiers

Programme pour **Windows, Mac et Linux** qui trie ses fichiers **un par un** : on voit le fichier en
grand, on décide avec les flèches du clavier.

**[Télécharger sur le site](https://yugo206.github.io/tri-fichiers/)**

![Tri d'une photo](docs/captures/02_photo.png)

## Ce qu'il fait

| Touche | Bouton | Effet |
| --- | --- | --- |
| `→` | **Garder** | le fichier reste à sa place (ou est rangé dans un dossier choisi) |
| `←` | **Supprimer** | le fichier part dans la **Corbeille** (récupérable) |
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
- **Onglet « Quoi de neuf ? »** : les notes de version, lues sur GitHub.
- **Première ouverture guidée** : thème, fichiers gardés, dossiers favoris, lecture automatique
  (quatre étapes qu'on peut passer, et refaire depuis les Paramètres).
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
| ![Première ouverture](docs/captures/23_premiere_ouverture_theme.png) | ![Quoi de neuf ?](docs/captures/28_quoi_de_neuf.png) |

## Télécharger

| Ordinateur | Fichier | Réglages enregistrés dans |
| --- | --- | --- |
| Windows, installé (s'ouvre plus vite) | `TriFichiers-Installation.exe` | `%APPDATA%\TriFichiers` |
| Windows, portable (clé USB) | `TriFichiers.exe` | à côté du programme |
| Mac, puce Apple | `TriFichiers-mac-arm64.dmg` | `~/Library/Application Support/TriFichiers` |
| Mac, processeur Intel | `TriFichiers-mac-x86_64.dmg` | `~/Library/Application Support/TriFichiers` |
| Linux 64 bits | `TriFichiers-linux-x86_64.AppImage` | `~/.config/TriFichiers` |

Tous sont sur la page **Releases** et se mettent à jour tout seuls. Le programme n'est pas signé
auprès de Microsoft ni d'Apple : le site explique comment passer l'avertissement de la première ouverture.

Sur Mac, `Cmd` remplace `Ctrl` et la touche `⌫` met à la Corbeille.

## Publier une nouvelle version

1. Changer le numéro dans `trifichiers/__init__.py` (`__version__`).
2. Écrire ses nouveautés dans `assets/nouveautes.md` : elles seront sur la page GitHub et dans « Quoi de neuf ? ».

Sur la branche principale, GitHub Actions teste et construit les trois systèmes, essaie de vraies mises à
jour, puis publie le tout en une seule fois, seulement si tout a réussi. Le site est mis en ligne ensuite.

## Pour les développeurs

```bash
pip install -r requirements.txt pytest
python main.py                    # lancer l'application
python -m pytest                  # tests
python tools/captures.py captures # captures d'écran de démonstration
pyinstaller TriFichiers.spec      # construire le programme du système utilisé (puis installer/)
```

Organisation du code (`trifichiers/`) :

| Fichier | Rôle |
| --- | --- |
| `app.py` | interface (Tkinter) |
| `session.py` | déroulement du tri : Garder / Supprimer / Ranger / Passer / Annuler |
| `actions.py` | Corbeille de chaque système (et restauration), déplacements sûrs |
| `scanner.py` | recherche et ordre des fichiers |
| `previews.py` | aperçus (images, PDF, Word, texte, infos audio/vidéo), photos floues ou sombres |
| `duplicates.py` | recherche des doublons (en arrière-plan) |
| `imageedit.py` | rotation des photos (sans perte quand c'est possible) |
| `media.py` | lecture vidéo / audio (FFmpeg) |
| `progress.py` | mémoire des fichiers déjà triés |
| `organize.py` | classement automatique par date ou type |
| `updater.py` | mise à jour automatique |
| `news.py` | onglet « Quoi de neuf ? » |
| `installation.py`, `system.py` | version portable ou installée, différences entre systèmes |
| `onboarding.py` | configuration à la première ouverture |
| `settings.py`, `logsetup.py`, `widgets.py` | réglages, journal, composants visuels |
