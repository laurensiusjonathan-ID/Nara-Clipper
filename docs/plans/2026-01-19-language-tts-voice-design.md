# Language-Specific TTS Voice for Hook Covers

## Problem
Hook cover Voice Over untuk video English masih menggunakan suara Indonesian (id-ID-ArdiNeural), sehingga aksen terdengar tidak natural.

## Solution
Implementasi language-based TTS voice selection dengan konfigurasi di Settings UI.

## Design

### 1. Configuration (config.py)

```python
TTS_VOICES = {
    "id": {
        "male": "id-ID-ArdiNeural",
        "female": "id-ID-GadisNeural",
        "default": "male",
    },
    "en": {
        "male": "en-US-GuyNeural",
        "female": "en-US-JennyNeural",
        "default": "male",
    },
}

TTS_VOICE_SELECTION = {
    "id": "male",  # Configurable via Settings UI
    "en": "male",
}

def get_tts_voice(language: str = None) -> str:
    # Returns voice name based on language and gender selection
```

### 2. Settings UI (settings.html)

New section "TTS Voice (Hook Cover)" dengan:
- Indonesian Voice dropdown: Ardi (Male) / Gadis (Female)
- English Voice dropdown: Guy (Male) / Jenny (Female)

### 3. Data Flow

```
Video Upload → Language Selection (dropdown)
     ↓
Job Metadata → whisper_language stored
     ↓
Processing → language passed to generate_cover()
     ↓
TTS Generation → config.get_tts_voice(language) → correct voice
```

### 4. Voice Options

| Language | Gender | Voice Name |
|----------|--------|------------|
| Indonesian | Male | id-ID-ArdiNeural |
| Indonesian | Female | id-ID-GadisNeural |
| English US | Male | en-US-GuyNeural |
| English US | Female | en-US-JennyNeural |

## Files Changed

1. `config.py` - TTS_VOICES config, get_tts_voice() function
2. `templates/settings.html` - TTS Voice section UI
3. `services/settings_manager.py` - TTS_VOICE_SELECTION in defaults
4. `services/hook_cover_generator.py` - language parameter, dynamic voice selection
5. `main.py` - Pass language to generate_cover() calls

## Future Extensions

- Add UK English voices (en-GB-RyanNeural, en-GB-SoniaNeural)
- Add more languages (Malay, Javanese, etc.)
- Per-clip language override
