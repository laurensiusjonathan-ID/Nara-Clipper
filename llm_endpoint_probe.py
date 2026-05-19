"""
Test script for LLM endpoints.
Reads provider credentials from environment variables only.
"""
import os
import requests


def get_required_env(name):
    value = (os.getenv(name) or '').strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def test_endpoint(name, base_url, api_key, model, format_type="anthropic"):
    """Test a single endpoint"""
    print(f"\n{'='*60}")
    print(f"Testing {name}")
    print(f"{'='*60}")
    print(f"Base URL: {base_url}")
    print(f"Model: {model}")
    print(f"Format: {format_type}")

    # Try different path combinations
    paths_to_test = [
        "",
        "/v1/chat/completions",
        "/v1/messages",
        "/messages",
    ]

    for path in paths_to_test:
        url = base_url + path
        print(f"\nTrying: {url}")

        # Prepare request based on format
        if format_type == "anthropic":
            headers = {
                "Content-Type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01"
            }
            payload = {
                "model": model,
                "max_tokens": 100,
                "messages": [
                    {"role": "user", "content": "Say 'test successful' in Indonesian"}
                ]
            }
        else:  # OpenAI format
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}"
            }
            payload = {
                "model": model,
                "max_tokens": 100,
                "messages": [
                    {"role": "user", "content": "Say 'test successful' in Indonesian"}
                ]
            }

        try:
            response = requests.post(url, headers=headers, json=payload, timeout=10)

            print(f"Status: {response.status_code}")

            if response.status_code == 200:
                try:
                    data = response.json()
                    # Try to extract message based on format
                    if format_type == "anthropic":
                        message = data.get("content", [{}])[0].get("text", "")
                    else:
                        message = data.get("choices", [{}])[0].get("message", {}).get("content", "")

                    print(f"[OK] SUCCESS!")
                    print(f"Response: {message[:100]}")
                    return url  # Return working URL
                except Exception as e:
                    print(f"[OK] 200 OK but parse error: {e}")
                    print(f"Raw response: {response.text[:200]}")
            else:
                print(f"[ERROR] Status {response.status_code}: {response.text[:200]}")

        except requests.exceptions.Timeout:
            print(f"[ERROR] Timeout after 10s")
        except requests.exceptions.ConnectionError:
            print(f"[ERROR] Connection failed")
        except Exception as e:
            print(f"[ERROR] {e}")

    return None

if __name__ == "__main__":
    print("\n" + "="*60)
    print("LLM ENDPOINT TESTING")
    print("="*60)

    results = {}

    # Test 1: Clipoxy (localhost)
    results["clipoxy"] = test_endpoint(
        name="Clipoxy (Localhost)",
        base_url="http://localhost:8317/api/provider/anthropic",
        api_key="DUMMY_API_KEY",
        model="gemini-3-pro-preview",
        format_type="anthropic"
    )

    # Test 2: VibeDev
    vibede_api_key = get_required_env("VIBEDE_API_KEY")
    results["vibede"] = test_endpoint(
        name="VibeDev API",
        base_url="https://api.vibe-dev.web.id",
        api_key=vibede_api_key,
        model="gemini-3-pro-preview",
        format_type="openai"  # Try OpenAI format first
    )

    # If VibeDev OpenAI failed, try Anthropic format
    if not results["vibede"]:
        print("\nRetrying VibeDev with Anthropic format...")
        results["vibede"] = test_endpoint(
            name="VibeDev API (Anthropic Format)",
            base_url="https://api.vibe-dev.web.id",
            api_key=vibede_api_key,
            model="gemini-3-pro-preview",
            format_type="anthropic"
        )

    # Test 3: Z.AI
    zai_api_key = get_required_env("ZAI_API_KEY")
    results["zai"] = test_endpoint(
        name="Z.AI API",
        base_url="https://api.z.ai/api/anthropic",
        api_key=zai_api_key,
        model="glm-4.7",
        format_type="anthropic"
    )

    # If Z.AI Anthropic failed, try OpenAI format
    if not results["zai"]:
        print("\nRetrying Z.AI with OpenAI format...")
        results["zai"] = test_endpoint(
            name="Z.AI API (OpenAI Format)",
            base_url="https://api.z.ai/api/anthropic",
            api_key=zai_api_key,
            model="glm-4.7",
            format_type="openai"
        )

    # Summary
    print("\n" + "="*60)
    print("SUMMARY")
    print("="*60)
    for name, url in results.items():
        if url:
            print(f"[OK] {name:15} WORKING -> {url}")
        else:
            print(f"[FAIL] {name:15} FAILED")
    print("="*60)
