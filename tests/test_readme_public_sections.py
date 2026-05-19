from pathlib import Path


def test_readme_has_public_sections():
    text = Path("README.md").read_text(encoding="utf-8")
    required = [
        "## Quick Start",
        "## Requirements",
        "## Configuration",
        "## Security",
        "## License",
    ]
    for section in required:
        assert section in text
