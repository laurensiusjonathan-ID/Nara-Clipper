# Z.AI Integration Complete

## What Was Added

### 1. Z.AI Provider Configuration
- **Provider name:** `zai`
- **Endpoint:** `https://api.z.ai/api/anthropic/v1/messages`
- **Format:** Anthropic (not OpenAI)
- **Model:** `glm-4.7`
- **Status:** ✅ Tested and working (200 OK)

### 2. UI Provider Selection
Added Z.AI option to Settings UI dropdown:
- VibeDev API (Cloud) - OpenAI format
- Clipoxy (Localhost) - OpenAI format
- **Z.AI API (Cloud) - Anthropic format** ← NEW

### 3. Anthropic Format Support
Added automatic format detection in `ai_clip_detector.py`:

**OpenAI Format** (VibeDev, Clipoxy):
```python
headers = {
    "Authorization": f"Bearer {api_key}"
}
payload = {
    "messages": [
        {"role": "system", "content": "..."},
        {"role": "user", "content": "..."}
    ]
}
```

**Anthropic Format** (Z.AI):
```python
headers = {
    "x-api-key": api_key,
    "anthropic-version": "2023-06-01"
}
payload = {
    "system": "...",  # Separate parameter
    "messages": [
        {"role": "user", "content": "..."}
    ]
}
```

## How Users Switch Providers

### Method 1: Via Settings UI
1. Open web app → Settings
2. Select "LLM API" section
3. Choose provider from dropdown:
   - **VibeDev API** → `gemini-3-pro-preview`
   - **Clipoxy** → `gemini-3-pro-preview`
   - **Z.AI API** → `glm-4.7`
4. Enter API key if required
5. Save settings

**Model automatically changes** based on provider selection.

### Method 2: Via config.py
```python
# Line 360 in config.py - Switch provider
LLM_API_PROVIDER = "zai"  # Options: "vibede", "clipoxy", "zai"

# Model is automatically selected:
# - vibede → gemini-3-pro-preview
# - clipoxy → gemini-3-pro-preview
# - zai → glm-4.7
```

### Method 3: Via Environment Variable
```bash
# Set provider
export LLM_API_PROVIDER=zai  # Auto-selects glm-4.7

# Set API key (if needed)
export LLM_API_KEY=your_zai_api_key_here
```

## Available Models Per Provider

| Provider | Default Model | Available Models |
|----------|---------------|------------------|
| **VibeDev** | `gemini-3-pro-preview` | gemini-3-flash-preview, gemini-3-pro-preview, gemini-2.5-flash, claude-sonnet-4-5 |
| **Clipoxy** | `gemini-3-pro-preview` | gemini-3-flash-preview, gemini-3-pro-preview, gemini-2.5-flash, claude-sonnet-4-5 |
| **Z.AI** | `glm-4.7` | glm-4.7 |

## Dynamic Model Selection

Model is now **automatically selected** based on provider:

```python
# Old way (manual)
LLM_MODEL = "gemini-3-pro-preview"  # Static

# New way (automatic)
def get_llm_model():
    provider = LLM_API_PROVIDERS.get(LLM_API_PROVIDER)
    return provider.get("default_model", "gemini-3-pro-preview")

LLM_MODEL = get_llm_model()  # Dynamic based on provider
```

**Example:**
```python
config.LLM_API_PROVIDER = "zai"
print(config.get_llm_model())  # Output: "glm-4.7"

config.LLM_API_PROVIDER = "vibede"
print(config.get_llm_model())  # Output: "gemini-3-pro-preview"
```

## API Key Storage

Z.AI API key is stored in:
1. **Hardcoded default** in `config.py` (line 369) - for testing
2. **Environment variable** `LLM_API_KEY` - recommended for production
3. **Settings UI** - saved to user settings file

**Current Z.AI Key:** `b75d7c8087e043c9b3dae5ec2f9edbfa.Ns72Q0eOnsCKsXOo`

## Test Results

### ✅ Anthropic Endpoint (Working)
```
URL: https://api.z.ai/api/anthropic/v1/messages
Status: 200 OK
Response: "API working"
Model: glm-4.7
Tokens: 18 input, 3 output
```

### ❌ OpenAI Endpoint (Balance Issue)
```
URL: https://api.z.ai/api/paas/v4/chat/completions
Status: 429 - Insufficient balance
Note: Separate quota pool from Anthropic endpoint
```

## Files Modified

1. **config.py**
   - Added `zai` provider with Anthropic format flag
   - Default provider set to `clipoxy` (localhost)

2. **services/ai_clip_detector.py**
   - Added automatic format detection
   - Dynamic headers based on provider
   - Dynamic payload structure (OpenAI vs Anthropic)

3. **templates/settings.html**
   - Added Z.AI option to provider dropdown

4. **Test files created:**
   - `test_zai.py` - Anthropic format test
   - `test_zai_openai.py` - OpenAI format test
   - `test_provider_switch.py` - Provider switching logic test
   - `API_FORMAT_COMPARISON.md` - Format documentation

## Usage Example

```python
# In your code, just use config settings
from services.ai_clip_detector import AIClipDetector

detector = AIClipDetector()
# Automatically uses correct format based on LLM_API_PROVIDER

clips = detector.detect_clips(
    transcript=transcript,
    video_duration=duration
)
```

The detector will automatically:
1. Check `config.LLM_API_PROVIDER`
2. Load provider config from `LLM_API_PROVIDERS`
3. Use Anthropic format if `format: "anthropic"`
4. Use OpenAI format otherwise
5. Parse response correctly for both formats

## Next Steps

1. **Test with real video processing** - verify full pipeline works with Z.AI
2. **Monitor token usage** - track costs across providers
3. **Add model dropdown to UI** - allow users to select model per provider
4. **Add provider health check** - ping endpoint before processing

## Notes

- **Z.AI uses Anthropic format** - different from OpenAI/VibeDev
- **Response parsing already supported both formats** - only request format needed update
- **Backward compatible** - existing VibeDev/Clipoxy users unaffected
- **Default is Clipoxy** - localhost proxy, no API key needed
