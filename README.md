# Tri Fichiers

Petit programme Windows **portable** (un seul `.exe`, rien à installer, fonctionne depuis une clé USB)
pour trier ses fichiers **un par un** : on voit l'aperçu, on décide **Garder** ou **Supprimer**.

## Fonctionnalités

- **Aperçu** de chaque fichier : photos (y compris HEIC des iPhone), PDF (1ʳᵉ page), Word / OpenOffice / RTF,
  fichiers texte, infos et pochette des musiques, durée des vidéos.
- **Garder** : le fichier reste à sa place, ou est rangé dans un dossier choisi (onglet *Paramètres*).
- **Supprimer** : le fichier part dans la **Corbeille Windows** (récupérable).
  - Sur une **clé USB** ou un lecteur réseau (pas de Corbeille), il est déplacé dans un dossier
    `_A_supprimer`, ou supprimé définitivement si tu le choisis dans les paramètres.
- **Passer** : décider plus tard ; à la fin, bouton *Revoir les fichiers passés*.
- **Annuler (Ctrl+Z)** : revient sur le dernier choix, même après une mise à la Corbeille.
- Sous-dossiers, fichiers cachés, types de fichiers et ordre de tri réglables.
- Thème **sombre** ou **clair**.
- Les paramètres sont enregistrés à côté du `.exe` (`TriFichiers_parametres.json`).

## Raccourcis clavier

| Touche | Action |
| --- | --- |
| `→` | Garder |
| `←` ou `Suppr` | Supprimer |
| `↓` ou `Espace` | Passer |
| `Ctrl+Z` ou `Retour arrière` | Annuler le dernier choix |
| `Entrée` ou double-clic | Ouvrir le fichier |
| `Ctrl+O` | Choisir un dossier |

Astuce : on peut **glisser un dossier sur l'icône** de `TriFichiers.exe` pour l'ouvrir directement.

## Télécharger le .exe

Le `.exe` est construit automatiquement par GitHub Actions à chaque mise à jour :

1. Onglet **Actions** du dépôt → dernier passage réussi de *Construire TriFichiers.exe*.
2. En bas, section **Artifacts** → `TriFichiers-windows` (un `.zip` contenant `TriFichiers.exe`).
3. Copier `TriFichiers.exe` où tu veux (bureau, clé USB…) et le lancer.

Pour les versions numérotées (tags `v1.0.0`…), le `.exe` est aussi joint à la page **Releases**.

> Le programme n'est pas signé numériquement : au premier lancement, Windows SmartScreen peut afficher
> « Windows a protégé votre ordinateur ». Cliquer sur **Informations complémentaires** puis **Exécuter quand même**.

## Pour les développeurs

```bash
pip install -r requirements.txt pytest
python main.py            # lancer l'application
python -m pytest          # tests
```

Organisation du code (`trifichiers/`) :

- `scanner.py` : recherche et tri des fichiers d'un dossier
- `actions.py` : Corbeille Windows (et restauration), déplacements, suppression
- `session.py` : déroulement du tri (Garder / Supprimer / Passer / Annuler), sans interface
- `previews.py` : préparation des aperçus
- `audio.py` : lecture audio intégrée (Windows)
- `app.py` : interface Tkinter
- `settings.py` : paramètres
