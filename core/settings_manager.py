import os
import json
from typing import Dict, Any

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER_CONFIG_PATH = os.path.join(BASE_DIR, 'user_config.json')

DEFAULT_SETTINGS = {
    'LLM_API_PROVIDER': 'vibede',
    'LLM_API_KEY': '',
    'HUGGINGFACE_TOKEN': '',
    'LLM_MODEL': 'gemini-3-flash-preview',
    'WHISPER_MODEL': 'medium',
    'WHISPER_LANGUAGE': 'id',
    'REFRAME_MODE': 'crop',
    'CAPTION_STYLE': 'hormozi',
    'HOOK_TEXT_STYLE': 'viral_pop',
    'TARGET_FORMATS': ['9:16'],
    'TTS_VOICE_SELECTION': {'id': 'male', 'en': 'male'},
    'AI_CLIP_DETECTION_ENABLED': True,
    'CAPTION_ENABLED': True,
    'REFRAMING_ENABLED': True,
    'FACE_CENTERING': True,
    'SPEAKER_AWARE_CENTERING': True,
    'SPEAKER_DETECTION_ENABLED': True,
    'MIN_CLIP_DURATION': 30,
    'MAX_CLIP_DURATION': 120,
    'AI_CLIP_MIN_DURATION': 30,
    'AI_CLIP_MAX_DURATION': 90,
    'AI_CLIP_TARGET_RATIO': 4,
    'AI_CLIP_MIN_COUNT': 8,
    'AI_CLIP_MAX_COUNT': 25,
    'VIRAL_SCORE_THRESHOLD': 75,
    'MAX_SPEAKERS': 2,
    'MIN_SPEAK_DURATION': 1.5,
    'PAN_DURATION': 0.3,
    'PORT': 5000,
    'DEBUG': False,
}


def load_user_config() -> Dict[str, Any]:
    if os.path.exists(USER_CONFIG_PATH):
        try:
            with open(USER_CONFIG_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return {}
    return {}


def save_user_config(config: Dict[str, Any]) -> None:
    with open(USER_CONFIG_PATH, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def get_current_settings() -> Dict[str, Any]:
    import config as app_config

    user_config = load_user_config()

    settings = {}
    for key, default in DEFAULT_SETTINGS.items():
        if key in user_config:
            settings[key] = user_config[key]
        elif hasattr(app_config, key):
            settings[key] = getattr(app_config, key)
        else:
            settings[key] = default

    env_llm_key = os.getenv('LLM_API_KEY', '')
    env_hf_token = os.getenv('HUGGINGFACE_TOKEN', '')
    if env_llm_key and not settings.get('LLM_API_KEY'):
        settings['LLM_API_KEY'] = env_llm_key
    if env_hf_token and not settings.get('HUGGINGFACE_TOKEN'):
        settings['HUGGINGFACE_TOKEN'] = env_hf_token

    return settings


def save_user_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    try:
        valid_keys = set(DEFAULT_SETTINGS.keys())
        filtered = {k: v for k, v in settings.items() if k in valid_keys}

        save_user_config(filtered)
        apply_settings_to_config(filtered)

        return {'success': True}
    except Exception as e:
        return {'success': False, 'error': str(e)}


def apply_settings_to_config(settings: Dict[str, Any]) -> None:
    import config as app_config

    for key, value in settings.items():
        if hasattr(app_config, key):
            setattr(app_config, key, value)

    # If provider changed, update URL and KEY
    if 'LLM_API_PROVIDER' in settings:
        setattr(app_config, 'LLM_API_URL', app_config.get_llm_api_url())
        setattr(app_config, 'LLM_API_KEY', app_config.get_llm_api_key())


def reset_to_defaults() -> None:
    if os.path.exists(USER_CONFIG_PATH):
        os.remove(USER_CONFIG_PATH)

    import config as app_config
    for key, value in DEFAULT_SETTINGS.items():
        if hasattr(app_config, key) and key not in ('LLM_API_KEY', 'HUGGINGFACE_TOKEN'):
            setattr(app_config, key, value)


def load_settings_on_startup() -> None:
    user_config = load_user_config()
    if user_config:
        apply_settings_to_config(user_config)
        # Log applied settings
        import config as app_config
        print(f"[Settings] Loaded user config. VIRAL_SCORE_THRESHOLD={getattr(app_config, 'VIRAL_SCORE_THRESHOLD', 'NOT SET')}")
