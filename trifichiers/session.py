"""Session de tri : liste des fichiers, position courante, historique pour annuler.

Ce module ne dépend pas de l'interface, ce qui permet de le tester facilement.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

from . import actions
from .actions import ActionError
from .organize import destination_folder
from .progress import ProgressStore
from .scanner import FileItem, norm
from .settings import Settings
from .system import IS_MAC, TRASH_NAME

log = logging.getLogger("trifichiers")

# Types d'action
KEEP = "keep"              # gardé, laissé en place
KEEP_MOVE = "keep_move"    # gardé, déplacé dans le dossier des fichiers gardés
MOVE = "move"              # rangé dans un autre dossier (bouton « Ranger »)
SKIP = "skip"              # passé (décision remise à plus tard)
TRASH = "trash"            # mis à la corbeille
FOLDER_TRASH = "folder"    # déplacé dans _A_supprimer (lecteur sans corbeille)
PERMANENT = "permanent"    # supprimé définitivement
RENAME = "rename"          # renommé (le fichier reste affiché)

DELETE_KINDS = (TRASH, FOLDER_TRASH, PERMANENT)
KEEP_KINDS = (KEEP, KEEP_MOVE)


@dataclass
class Action:
    kind: str
    item: FileItem
    original_path: str
    current_path: str | None = None
    info_path: str | None = None


@dataclass
class Stats:
    kept: int = 0
    moved: int = 0
    deleted: int = 0
    skipped: int = 0
    freed_bytes: int = 0

    @property
    def total(self) -> int:
        return self.kept + self.moved + self.deleted + self.skipped


@dataclass
class SortSession:
    root_folder: str
    items: list[FileItem]
    settings: Settings
    owner_hwnd: int = 0
    progress: ProgressStore | None = None
    index: int = 0
    history: list[Action] = field(default_factory=list)
    stats: Stats = field(default_factory=Stats)
    skipped: list[FileItem] = field(default_factory=list)
    handled: set[str] = field(default_factory=set)
    resumed_count: int = 0

    def __post_init__(self) -> None:
        self.items = self._filter_done(self.items)

    def _filter_done(self, items: list[FileItem]) -> list[FileItem]:
        """Retire les fichiers déjà triés lors d'une séance précédente."""
        if self.progress is None:
            return items
        remaining = [it for it in items if self.progress.decision(it) is None]
        self.resumed_count = len(items) - len(remaining)
        return remaining

    # --- état --------------------------------------------------------------
    @property
    def current(self) -> FileItem | None:
        return self.items[self.index] if 0 <= self.index < len(self.items) else None

    @property
    def total(self) -> int:
        return len(self.items)

    @property
    def finished(self) -> bool:
        return self.index >= len(self.items)

    @property
    def can_undo(self) -> bool:
        return bool(self.history)

    def upcoming(self, count: int) -> list[FileItem]:
        return self.items[self.index + 1:self.index + 1 + count]

    @property
    def trash_folder(self) -> str:
        return os.path.join(self.root_folder, actions.TRASH_FOLDER_NAME)

    def delete_mode(self, item: FileItem | None = None) -> str:
        """Comment sera supprimé le fichier : corbeille, dossier _A_supprimer ou définitif."""
        item = item or self.current
        if item is None or actions.has_recycle_bin(item.path):
            return TRASH
        return PERMANENT if self.settings.no_trash_action == "permanent" else FOLDER_TRASH

    # --- décisions ---------------------------------------------------------
    def _require_current(self) -> FileItem:
        item = self.current
        if item is None:
            raise ActionError("Il n'y a plus de fichier à trier.")
        if not os.path.lexists(item.path):
            if not os.path.isdir(self.root_folder):
                raise ActionError("Le dossier n'est plus accessible (clé USB retirée ?).")
            raise ActionError(f"Le fichier « {item.name} » n'existe plus (déplacé ou supprimé ailleurs ?).")
        return item

    def _record(self, action: Action) -> Action:
        self.history.append(action)
        self.handled.add(norm(action.original_path))
        kind = action.kind
        if kind in KEEP_KINDS:
            self.stats.kept += 1
        elif kind == MOVE:
            self.stats.moved += 1
        elif kind == SKIP:
            self.stats.skipped += 1
            self.skipped.append(action.item)
        else:
            self.stats.deleted += 1
            self.stats.freed_bytes += action.item.size
        if action.current_path:
            action.item.path = action.current_path
        if self.progress is not None and kind in (KEEP, KEEP_MOVE, MOVE):
            # Marqué « déjà trié » (même s'il a été rangé dans un sous-dossier du dossier trié).
            self.progress.mark(action.item.path, action.item.size, kind)
        log.info("%s : %s%s", kind, action.original_path,
                 f" -> {action.current_path}" if action.current_path else "")
        self.index += 1
        return action

    def _move_into(self, base_folder: str, kind: str) -> Action:
        item = self._require_current()
        original = item.path
        target = destination_folder(base_folder, item, self.settings.organize_by)
        if norm(os.path.dirname(original)) == norm(target):
            return self._record(Action(KEEP if kind == KEEP_MOVE else kind, item, original))
        new_path = actions.move_to_folder(original, target)
        return self._record(Action(kind, item, original, current_path=new_path))

    def keep(self) -> Action:
        if self.settings.keep_action == "move":
            if not self.settings.keep_folder:
                raise ActionError("Choisis d'abord le dossier où ranger les fichiers gardés (onglet Paramètres).")
            return self._move_into(self.settings.keep_folder, KEEP_MOVE)
        item = self._require_current()
        return self._record(Action(KEEP, item, item.path))

    def move_to(self, folder: str) -> Action:
        """Bouton « Ranger » : déplace le fichier dans le dossier donné."""
        if not folder:
            raise ActionError("Aucun dossier choisi.")
        return self._move_into(folder, MOVE)

    def skip(self) -> Action:
        item = self.current
        if item is None:
            raise ActionError("Il n'y a plus de fichier à trier.")
        return self._record(Action(SKIP, item, item.path))

    def delete(self, mode: str | None = None) -> Action:
        item = self._require_current()
        original = item.path
        mode = mode or self.delete_mode(item)
        if mode == TRASH:
            data_path, info_path = actions.send_to_trash(original, self.owner_hwnd)
            return self._record(Action(TRASH, item, original, current_path=data_path, info_path=info_path))
        if mode == FOLDER_TRASH:
            new_path = actions.move_to_folder(original, self.trash_folder)
            return self._record(Action(FOLDER_TRASH, item, original, current_path=new_path))
        if mode == PERMANENT:
            actions.delete_permanently(original)
            return self._record(Action(PERMANENT, item, original))
        raise ValueError(f"mode de suppression inconnu : {mode}")

    # --- annulation --------------------------------------------------------
    def undo(self) -> Action | None:
        """Annule la dernière décision et revient sur le fichier concerné."""
        if not self.history:
            return None
        action = self.history[-1]
        item = action.item
        name = os.path.basename(action.original_path)

        if action.kind == RENAME:
            item.path = actions.rename_file(item.path, os.path.basename(action.original_path))
            self.history.pop()
            log.info("renommage annulé : %s", action.original_path)
            if item is not self.current:
                self._bring_back(item)
            return action
        if action.kind == PERMANENT:
            self.history.pop()
            raise ActionError(f"« {name} » a été supprimé définitivement : impossible de le récupérer.")
        if action.kind == TRASH:
            if not action.current_path:
                self.history.pop()
                raise ActionError(
                    f"« {name} » est dans la Corbeille, mais je ne l'y retrouve pas automatiquement. "
                    f"Ouvre {TRASH_NAME} et choisis « {'Remettre' if IS_MAC else 'Restaurer'} »."
                )
            item.path = actions.restore_from_trash(action.current_path, action.info_path, action.original_path)
        elif action.kind in (KEEP_MOVE, MOVE, FOLDER_TRASH):
            moved_path = action.current_path or item.path
            if self.progress is not None:
                self.progress.unmark(moved_path)
            item.path = actions.move_back(moved_path, action.original_path)
        else:
            item.path = action.original_path

        self.history.pop()
        self.handled.discard(norm(action.original_path))
        if self.progress is not None:
            self.progress.unmark(action.original_path)
        if action.kind in KEEP_KINDS:
            self.stats.kept -= 1
        elif action.kind == MOVE:
            self.stats.moved -= 1
        elif action.kind == SKIP:
            self.stats.skipped -= 1
            if item in self.skipped:
                self.skipped.remove(item)
        else:
            self.stats.deleted -= 1
            self.stats.freed_bytes -= item.size
        log.info("annulé %s : %s", action.kind, action.original_path)

        self._bring_back(item)
        return action

    def _bring_back(self, item: FileItem) -> None:
        """Remet `item` comme fichier affiché (normalement, c'est celui juste avant)."""
        for pos in range(min(self.index, len(self.items)) - 1, -1, -1):
            if self.items[pos] is item:
                # Les fichiers déjà décidés restent avant la position courante.
                self.items.pop(pos)
                self.index -= 1
                self.items.insert(self.index, item)
                return
        self.items.insert(self.index, item)

    # --- listes ------------------------------------------------------------
    def replace_items(self, new_items: list[FileItem]) -> None:
        """Remplace la liste (ex. après changement de filtres) sans reproposer les fichiers déjà triés."""
        self.items = [it for it in self._filter_done(new_items) if norm(it.path) not in self.handled]
        self.index = 0

    def review_skipped(self) -> int:
        """Repropose les fichiers passés qui existent encore."""
        pending = [it for it in self.skipped if os.path.lexists(it.path)]
        for it in pending:
            self.handled.discard(norm(it.path))
        self.skipped = []
        self.stats.skipped = 0
        self.items = pending
        self.index = 0
        # Les décisions précédentes ne concernent plus cette nouvelle liste.
        self.history = [a for a in self.history if a.kind != SKIP]
        return len(pending)

    # --- renommer -----------------------------------------------------------
    def rename_current(self, new_name: str) -> Action:
        """Renomme le fichier affiché (annulable avec Ctrl+Z ou Cmd+Z)."""
        item = self._require_current()
        original = item.path
        new_path = actions.rename_file(original, new_name)
        if new_path != original:
            item.path = new_path
            action = Action(RENAME, item, original, current_path=new_path)
            self.history.append(action)
            log.info("renommé : %s -> %s", original, new_path)
            return action
        return Action(RENAME, item, original, current_path=original)

    # --- dossier _A_supprimer --------------------------------------------------
    def trash_folder_content(self) -> tuple[int, int]:
        """(nombre de fichiers, taille) du dossier _A_supprimer."""
        if not os.path.isdir(self.trash_folder):
            return 0, 0
        return actions.folder_content(self.trash_folder)

    def empty_trash_folder(self) -> tuple[int, int]:
        """Supprime définitivement le dossier _A_supprimer. Renvoie ce qui a été libéré."""
        content = self.trash_folder_content()
        actions.empty_folder(self.trash_folder)
        for action in self.history:
            if action.kind == FOLDER_TRASH:
                action.kind = PERMANENT  # plus récupérable
        log.info("dossier %s vidé (%d fichiers)", self.trash_folder, content[0])
        return content

    def save_progress(self) -> None:
        if self.progress is not None:
            self.progress.save()
