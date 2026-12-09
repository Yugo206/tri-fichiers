from trifichiers.settings import Settings, load_settings, save_settings


def test_roundtrip(tmp_path):
    path = tmp_path / "p.json"
    s = Settings(keep_action="move", keep_folder="D:/Garde", include_subfolders=True,
                 categories=["image", "video"], sort_order="size_big", theme="light")
    assert save_settings(s, [path]) == path
    loaded = load_settings([path])
    assert loaded == s


def test_invalid_values_fall_back_to_defaults(tmp_path):
    path = tmp_path / "p.json"
    path.write_text('{"keep_action": "n_importe", "theme": 3, "categories": ["image", "zzz"], '
                    '"include_subfolders": "oui", "inconnu": 1}', encoding="utf-8")
    s = load_settings([path])
    assert s.keep_action == "stay"
    assert s.theme == "dark"
    assert s.categories == ["image"]
    assert s.include_subfolders is True  # valeur invalide -> défaut


def test_migration_from_version_1(tmp_path):
    path = tmp_path / "p.json"
    path.write_text('{"include_subfolders": false, "sort_order": "type", "theme": "light"}', encoding="utf-8")
    s = load_settings([path])
    assert s.include_subfolders is True  # nouveauté v2 : activé par défaut
    assert (s.sort_order, s.group_by_type) == ("name", True)
    assert s.theme == "light"
    assert s.settings_version == 2


def test_category_order_and_favorites_are_cleaned(tmp_path):
    path = tmp_path / "p.json"
    path.write_text('{"settings_version": 2, "category_order": ["video", "video", "zzz", "image"], '
                    '"favorite_folders": ["A", "A", "", 3, "B"], "volume": 7}', encoding="utf-8")
    s = load_settings([path])
    assert s.category_order == ["video", "image", "audio", "document", "other"]
    assert s.favorite_folders == ["A", "B"]
    assert s.volume == 1.0


def test_corrupted_file_and_fallback_location(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{pas du json", encoding="utf-8")
    good = tmp_path / "good.json"
    save_settings(Settings(theme="light"), [good])
    assert load_settings([bad, good]).theme == "light"
    assert (tmp_path / "bad.json.bak").exists()  # fichier abîmé mis de côté
    assert load_settings([tmp_path / "absent.json"]) == Settings()
