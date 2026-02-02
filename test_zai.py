"""Test Z.AI Anthropic API endpoint"""
import requests
import json

# Z.AI config
API_KEY = "b75d7c8087e043c9b3dae5ec2f9edbfa.Ns72Q0eOnsCKsXOo"
BASE_URL = "https://api.z.ai/api/anthropic"
MODEL = "glm-4.7"

print(f"Testing Z.AI Anthropic API...")
print(f"URL: {BASE_URL}/v1/messages")
print(f"Model: {MODEL}")
print()

# Anthropic Messages API format
payload = {
    "model": MODEL,
    "max_tokens": 50,
    "messages": [
        {"role": "user", "content": "Say 'API is working' in 3 words or less."}
    ]
}

headers = {
    "Content-Type": "application/json",
    "x-api-key": API_KEY,
    "anthropic-version": "2023-06-01"
}

try:
    print(f"Sending request...")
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
        print("Full Response:")
        print(json.dumps(data, indent=2))
        print()

        # Extract content from Anthropic format
        if 'content' in data and len(data['content']) > 0:
            content = data['content'][0]['text']
            print(f"✅ SUCCESS! API Response: {content}")
        else:
            print("WARNING: Unexpected response format")
    else:
        print(f"❌ FAILED! Status {response.status_code}")
        print("Response:", response.text)

except Exception as e:
    print(f"❌ ERROR: {e}")
