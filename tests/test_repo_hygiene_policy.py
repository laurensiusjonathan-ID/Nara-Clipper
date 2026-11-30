from pathlib import Path


def _non_comment_gitignore_patterns(text: str) -> set[str]:
    return {
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }


def test_public_hygiene_patterns_exist_in_gitignore():
    gitignore = Path('.gitignore').read_text(encoding='utf-8')
    patterns = _non_comment_gitignore_patterns(gitignore)

    required = {
        '.env',
        'uploader/tokens/*.json',
        'output/',
        'temp/',
        # vps/ deployment writes account cookies, OAuth tokens and agent state
        # inside the repo folder (see vps/DEPLOYMENT.md) — all must stay ignored
        'vps/cookies.txt',
        'vps/cookies/',
        'vps/agent-data/',
        'vps/agent/tokens/',
        'vps/agent/config/channels.json',
    }

    for pattern in required:
        assert pattern in patterns

    assert Path('.env.example').exists()
