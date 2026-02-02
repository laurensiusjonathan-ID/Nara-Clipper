"""Test Z.AI with full clip detection prompt"""
import requests
import json

API_KEY = "b75d7c8087e043c9b3dae5ec2f9edbfa.Ns72Q0eOnsCKsXOo"
BASE_URL = "https://api.z.ai/api/anthropic"
MODEL = "glm-4.7"

print("Testing Z.AI with full clip detection prompt...")
print(f"URL: {BASE_URL}/v1/messages")
print(f"Model: {MODEL}")
print()

# Simplified clip detection prompt
system_prompt = """You are an expert at identifying viral-worthy moments in video transcripts.
Analyze the transcript and identify 3-5 potential clips that would perform well on TikTok/Shorts.

Return a JSON array of clips with this format:
[
  {
    "start_time": 10.5,
    "end_time": 45.2,
    "reason": "Strong hook with surprising fact",
    "score": 8
  }
]
"""

user_message = """Transcript (timestamps in seconds):

[0.0-5.5] "Halo semuanya, hari ini gue mau share sesuatu yang shocking"
[5.5-12.0] "Ternyata 90% orang salah cara minum kopi"
[12.0-20.5] "Kalau lu minum kopi pas perut kosong, ini yang terjadi"
[20.5-35.0] "Cortisol level lu bakal naik drastis, bikin stress makin parah"
[35.0-45.5] "Solusinya? Minum kopi minimal 1 jam setelah bangun tidur"

Identify the best clips for viral shorts."""

payload = {
    "model": MODEL,
    "max_tokens": 1000,
    "system": system_prompt,
    "messages": [
        {"role": "user", "content": user_message}
    ]
}

headers = {
    "Content-Type": "application/json",
    "x-api-key": API_KEY,
    "anthropic-version": "2023-06-01"
}

try:
    print("Sending full clip detection request...")
    response = requests.post(
        f"{BASE_URL}/v1/messages",
        headers=headers,
        json=payload,
        timeout=30
    )

    print(f"Status Code: {response.status_code}")
    print()

    if response.status_code == 200:
        data = response.json()

        # Extract content
        if 'content' in data and len(data['content']) > 0:
            content = data['content'][0]['text']
            print("API Response:")
            print(content)
            print()
            print("SUCCESS! API can handle full clip detection prompts")

            # Show token usage
            if 'usage' in data:
                print(f"Token usage: {data['usage']['input_tokens']} in, {data['usage']['output_tokens']} out")
        else:
            print("WARNING: Unexpected response format")
            print(json.dumps(data, indent=2))
    else:
        print(f"FAILED! Status {response.status_code}")
        print("Response:", response.text)

except Exception as e:
    print(f"ERROR: {e}")
