"""Session de tri : liste des fichiers, position courante, historique pour annuler.

Ce module ne dépend pas de l'interface, ce qui permet de le tester facilement.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from . import actions
from .actions import ActionError
from .scanner import FileItem, norm
from .settings import Settings

# Types d'action
KEEP = "keep"              # gardé, laissé en place
KEEP_MOVE = "keep_move"    # gardé, déplacé dans le dossier choisi
SKIP = "skip"              # passé (décision remise à plus tard)
TRASH = "trash"            # mis à la corbeille
FOLDER_TRASH = "folder"    # déplacé dans _A_supprimer (lecteur sans corbeille)
PERMANENT = "permanent"    # supprimé définitivement

DELETE_KINDS = (TRASH, FOLDER_TRASH, PERMANENT)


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
    deleted: int = 0
    skipped: int = 0

    @property
    def total(self) -> int:
        return self.kept + self.deleted + self.skipped


@dataclass
class SortSession:
    root_folder: str
    items: list[FileItem]
    settings: Settings
    owner_hwnd: int = 0
    index: int = 0
    history: list[Action] = field(default_factory=list)
    stats: Stats = field(default_factory=Stats)
    skipped: list[FileItem] = field(default_factory=list)
    handled: set[str] = field(default_factory=set)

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
            raise ActionError(f"Le fichier « {item.name} » n'existe plus (déplacé ou supprimé ailleurs ?).")
        return item

    def _record(self, action: Action) -> Action:
        self.history.append(action)
        self.handled.add(norm(action.original_path))
        if action.kind in (KEEP, KEEP_MOVE):
            self.stats.kept += 1
        elif action.kind == SKIP:
            self.stats.skipped += 1
            self.skipped.append(action.item)
        else:
            self.stats.deleted += 1
        if action.current_path:
            action.item.path = action.current_path
        self.index += 1
        return action

    def keep(self) -> Action:
        item = self._require_current()
        original = item.path
        if self.settings.keep_action == "move":
            dest_folder = self.settings.keep_folder
            if not dest_folder:
                raise ActionError("Choisis d'abord le dossier où ranger les fichiers gardés (onglet Paramètres).")
            if norm(os.path.dirname(original)) == norm(dest_folder):
                return self._record(Action(KEEP, item, original))
            new_path = actions.move_to_folder(original, dest_folder)
            return self._record(Action(KEEP_MOVE, item, original, current_path=new_path))
        return self._record(Action(KEEP, item, original))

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

        if action.kind == PERMANENT:
            self.history.pop()
            raise ActionError(
                f"« {os.path.basename(action.original_path)} » a été supprimé définitivement : "
                "impossible de le récupérer."
            )
        if action.kind == TRASH:
            if not action.current_path:
                self.history.pop()
                raise ActionError(
                    f"« {os.path.basename(action.original_path)} » est dans la Corbeille, mais je ne l'y "
                    "retrouve pas automatiquement. Ouvre la Corbeille Windows et choisis « Restaurer »."
                )
            item.path = actions.restore_from_trash(action.current_path, action.info_path, action.original_path)
        elif action.kind in (KEEP_MOVE, FOLDER_TRASH):
            item.path = actions.move_back(action.current_path or item.path, action.original_path)
        else:
            item.path = action.original_path

        self.history.pop()
        self.handled.discard(norm(action.original_path))
        if action.kind in (KEEP, KEEP_MOVE):
            self.stats.kept -= 1
        elif action.kind == SKIP:
            self.stats.skipped -= 1
            if item in self.skipped:
                self.skipped.remove(item)
        else:
            self.stats.deleted -= 1

        # On revient sur le fichier : normalement c'est celui juste avant.
        if self.index > 0 and self.items[self.index - 1] is item:
            self.index -= 1
        else:
            self.items.insert(self.index, item)
        return action

    # --- listes ------------------------------------------------------------
    def replace_items(self, new_items: list[FileItem]) -> None:
        """Remplace la liste (ex. après changement de filtres) sans reproposer les fichiers déjà triés."""
        self.items = [it for it in new_items if norm(it.path) not in self.handled]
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
