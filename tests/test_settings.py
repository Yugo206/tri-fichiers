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
    assert s.include_subfolders is False


def test_corrupted_file_and_fallback_location(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{pas du json", encoding="utf-8")
    good = tmp_path / "good.json"
    save_settings(Settings(theme="light"), [good])
    assert load_settings([bad, good]).theme == "light"
    assert load_settings([tmp_path / "absent.json"]) == Settings()
