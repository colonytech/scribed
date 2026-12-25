"""Configuration loader for scribed with automatic bundled-asset resolution."""
import json
import os
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PACKAGE_ROOT / "assets"

BUNDLED_DEFAULTS = {
    "ranker_model_path": str(ASSETS_DIR / "ranker_model.json"),
    "operator_profile_path": str(ASSETS_DIR / "operator-profile.json"),
    "voice_path": str(ASSETS_DIR / "voice.md"),
    "voice_profile_path": str(ASSETS_DIR / "voice_profile.json"),
    "meter_model_path": str(ASSETS_DIR / "meter_model.json"),
    "brands_path": str(ASSETS_DIR / "colony-brands.json"),
}

DEFAULT_LOWERCASE_BRANDS = []


def config_dir() -> Path:
    explicit = os.environ.get("SCRIBE_CONFIG_DIR") or os.environ.get("COLONY_SCRIBE_CONFIG_DIR")
    if explicit:
        return Path(explicit)
    return Path.home() / ".config/scribed"


def load_local_config() -> dict:
    p = config_dir() / "config.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_setting(env_key: str, cfg_key: str, default=None):
    v = os.environ.get(env_key, "").strip()
    if v:
        return v
    cfg = load_local_config()
    cv = cfg.get(cfg_key)
    if cv is not None and str(cv).strip() != "":
        return cv
    if default is not None:
        return default
    bundled = BUNDLED_DEFAULTS.get(cfg_key)
    if bundled and os.path.isfile(bundled):
        return bundled
    return None


def resolve_profile(filename: str, env_key: str, cfg_key: str) -> Path:
    val = get_setting(env_key, cfg_key, None)
    if val:
        p = Path(os.path.expanduser(str(val)))
        if p.is_file():
            return p
    bundled = ASSETS_DIR / filename
    if bundled.is_file():
        return bundled
    return config_dir() / filename


def brand_profile() -> dict:
    p = resolve_profile("colony-brands.json", "SCRIBE_BRANDS_PATH", "brands_path")
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            pass
    return {}


def colony_lowercase_brands() -> list[str]:
    configured = brand_profile().get("lowercase_required")
    env = os.environ.get("SCRIBE_BRAND_LOWERCASE", "").split(",")
    declared = configured if isinstance(configured, list) else []
    additions = (x.strip().lower() for x in [*declared, *env] if isinstance(x, str) and x.strip())
    return list(dict.fromkeys([*DEFAULT_LOWERCASE_BRANDS, *additions]))


def meter_proxy_url() -> str:
    return str(get_setting("SCRIBE_METER_PROXY_URL", "meter_proxy_url", "") or "").strip()


def direct_meter_is_configured() -> bool:
    pub = get_setting("SCRIBE_SUBSTACK_PUB", "substack_pub", "")
    did = get_setting("SCRIBE_SCAN_DRAFT_ID", "scan_draft_id", 0)
    try:
        did_int = int(did or 0)
    except Exception:
        did_int = 0
    return bool(str(pub or "").strip() and did_int > 0)


def meter_is_configured() -> bool:
    return bool(meter_proxy_url()) or direct_meter_is_configured()


def default_meter_bar() -> int:
    raw = get_setting("SCRIBE_DEFAULT_BAR", "default_bar", 94)
    try:
        return int(raw)
    except Exception:
        return 94
