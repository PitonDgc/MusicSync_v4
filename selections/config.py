"""Конфигурация модуля «Подборки».

Хранится в блоке `selections` файла config.json. При отсутствии блока
используются значения по умолчанию (и записываются при первом сохранении).
Папка подборок живёт внутри корневой папки музыки: <музыка>/selections,
а каждый день — в подпапке «ДД_ММ» (например 26_02).
"""
import services

DEFAULTS = {
    "history_days": 7,
    "preload_days": 1,
    "track_repeat_days": 30,
    "artist_repeat_days": 60,
    "album_repeat_days": 90,
    "tracks_per_day": 10,
    "max_tracks_per_artist_per_day": 1,
    "album_min_tracks": 5,
    "album_max_tracks": 30,
    "artist_max_tracks": 10,
    "min_track_seconds": 45,
    "duration_tolerance": 0.5,
    "staging_dir": "",
    "download_timeout": 300,
    "resolve_timeout": 45,
    "auto_preload": True,
    "category_weights": {
        "popular": 0.15,
        "underrated": 0.15,
        "experiment": 0.15,
        "similar": 0.15,
        "foreign": 0.10,
        "new": 0.10,
        "rising": 0.10,
        "legend": 0.05,
        "random": 0.05,
    },
}


def _merge(defaults, data):
    out = dict(defaults)
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, dict) and isinstance(defaults.get(k), dict):
                out[k] = _merge(defaults[k], v)
            else:
                out[k] = v
    return out


def load():
    """Возвращает настройки подборок (с дефолтами и без записи на диск)."""
    cfg = services.load_config()
    return _merge(DEFAULTS, cfg.get("selections"))


def save(patch):
    """Сохраняет переданные ключи в блок selections config.json."""
    cfg = services.load_config()
    cur = _merge(DEFAULTS, cfg.get("selections"))
    cur.update(patch)
    cfg["selections"] = cur
    services.save_config(cfg)
    return cur


def staging_dir():
    """Корневая папка подборок (внутри корневой папки музыки).

    Путь по умолчанию — <музыка>/selections. Старая папка по умолчанию
    (selections_cache рядом с приложением) мигрирует автоматически."""
    import os

    cfg = load()
    d = cfg.get("staging_dir") or ""
    legacy = str(services.BASE_DIR / "selections_cache")
    if not d or os.path.normcase(os.path.abspath(d)) == os.path.normcase(os.path.abspath(legacy)):
        d = os.path.join(str(services.MUSIC_ROOT), "selections")
    os.makedirs(d, exist_ok=True)
    return d
