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
        'automation/nara-youtube-agent/tokens/*.json',
        'output/',
        'temp/',
    }

    for pattern in required:
        assert pattern in patterns

    assert Path('.env.example').exists()
