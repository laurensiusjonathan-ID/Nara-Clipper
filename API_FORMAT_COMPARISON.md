# OpenAI vs Anthropic API Format Comparison

## 1. Request Headers

### OpenAI Format (VibeDev, Clipoxy)
```python
headers = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {api_key}"
}
```

### Anthropic Format (Z.AI)
```python
headers = {
    "Content-Type": "application/json",
    "x-api-key": api_key,
    "anthropic-version": "2023-06-01"
}
```

---

## 2. Request Payload

### OpenAI Format
```python
payload = {
    "model": "gemini-3-pro-preview",
    "messages": [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Analyze this transcript..."}
    ],
    "max_tokens": 4096,
    "temperature": 0.3
}
```

**Key points:**
- Uses `messages` array
- System message is a regular message with `role: "system"`
- Simple flat structure

### Anthropic Format
```python
payload = {
    "model": "glm-4.7",
    "system": "You are a helpful assistant.",  # SEPARATE parameter!
    "messages": [
        {"role": "user", "content": "Analyze this transcript..."}
    ],
    "max_tokens": 4096,
    "temperature": 0.3
}
```

**Key points:**
- Uses `messages` array BUT system is separate
- System prompt is a top-level `system` parameter
- NO system role in messages array
- Only `user` and `assistant` roles allowed in messages

---

## 3. Response Format

### OpenAI Format
```json
{
  "choices": [
    {
      "message": {
        "role": "assistant",
        "content": "..."
      }
    }
  ],
  "usage": {
    "prompt_tokens": 100,
    "completion_tokens": 50,
    "total_tokens": 150
  }
}
```

### Anthropic Format (already handled in code!)
```json
{
  "id": "msg_...",
  "type": "message",
  "role": "assistant",
  "content": [
    {
      "type": "text",
      "text": "..."
    }
  ],
  "usage": {
    "input_tokens": 100,
    "output_tokens": 50
  }
}
```

---

## 4. Code Changes Needed

### Current Code (OpenAI only)
```python
# Line 438-446 in ai_clip_detector.py
payload = {
    "model": self.model,
    "messages": [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt}
    ],
    "max_tokens": 4096,
    "temperature": 0.3
}

headers = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {self.api_key}"
}
```

### Proposed Changes (Dynamic)
```python
# Detect provider format
provider = config.LLM_API_PROVIDER
is_anthropic = provider in ["zai"]  # Add more Anthropic providers here

# Build headers based on provider
if is_anthropic:
    headers = {
        "Content-Type": "application/json",
        "x-api-key": self.api_key,
        "anthropic-version": "2023-06-01"
    }
else:
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {self.api_key}"
    }

# Build payload based on provider
if is_anthropic:
    payload = {
        "model": self.model,
        "system": system_prompt,  # Separate system parameter
        "messages": [
            {"role": "user", "content": user_prompt}
        ],
        "max_tokens": 4096,
        "temperature": 0.3
    }
else:
    payload = {
        "model": self.model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        "max_tokens": 4096,
        "temperature": 0.3
    }
```

---

## 5. Summary of Differences

| Aspect | OpenAI | Anthropic |
|--------|---------|-----------|
| Auth Header | `Authorization: Bearer {key}` | `x-api-key: {key}` |
| System Prompt | Inside messages array | Separate `system` param |
| Message Roles | system, user, assistant | user, assistant only |
| Response Content | `choices[0].message.content` | `content[0].text` |
| Token Field | `completion_tokens` | `output_tokens` |

---

## 6. Lines to Change

**File:** `services/ai_clip_detector.py`

**Lines to modify:**
- Line 420-430: Add provider detection
- Line 438-446: Dynamic payload building
- Line 449-454: Dynamic headers

**Total changes:** ~35 lines (includes provider detection logic)

**Backward compatibility:** ✅ YES - existing OpenAI providers (vibede, clipoxy) will work unchanged
