# envlint

**Zero-dependency .env file linter** — catch syntax errors, duplicate keys, hardcoded secrets, and inconsistencies before they bite you at runtime.

## Why?

- `dotenv-linter` (Python) needs 5 dependencies (attrs, click, ply, etc.)
- `envlint` on PyPI needs 3 dependencies (pyyaml, rich, typer)
- `dotenv-linter` (Rust) needs the Rust toolchain
- `.env` files are in **every project** but have no standard validation

This tool has **zero dependencies** — just Python's standard library.

## Installation

```bash
# Just run it (single file, no deps)
python envlint.py

# Or install
pip install .
envlint
```

## Usage

```bash
# Lint .env in current directory
envlint

# Lint a specific file
envlint .env.production

# Compare with .env.example (find missing keys)
envlint .env --compare .env.example

# Detailed output with fix suggestions
envlint --verbose

# Only show errors (skip warnings/info)
envlint --severity error

# JSON output
envlint --json

# CI mode (exit 1 if errors found)
envlint --check
```

## What It Checks

### Errors (🔴)
| Rule | Description |
|------|-------------|
| E01 | Syntax errors (missing `=`, unclosed quotes) |
| E02 | Duplicate keys (last one wins silently) |
| E03 | Invalid key format (must be `[A-Z_][A-Z0-9_]*`) |
| E04 | Hardcoded secrets (GitHub PATs, AWS keys, OpenAI keys, high-entropy passwords) |

### Warnings (🟡)
| Rule | Description |
|------|-------------|
| W01 | Empty values (potentially unintentional) |
| W02 | Non-uppercase keys (convention is `UPPER_SNAKE_CASE`) |
| W03 | Inconsistent quoting style |
| W04 | Spaces around `=` (breaks in most shells) |
| W05 | Trailing whitespace |
| W06 | Keys not in alphabetical order |
| W07 | URL issues (unquoted special chars, HTTP instead of HTTPS) |
| W08 | Mixed boolean representations (`true`/`yes`/`on`/`1`) |
| W09 | Very long values (>500 chars) |
| W10 | Mixed `export` prefix usage |

### Comparison (vs .env.example)
| Rule | Description |
|------|-------------|
| C01 | Missing key (in example but not in .env) |
| C02 | Extra key (in .env but not in example) |

## Example Output

```
  envlint — .env File Linter
  ────────────────────────────────────────
  Score: 83.0/100 (B)
  Findings: 3 (2 errors, 0 warnings)

  📄 .env
    ⚪ L  3 [W06] Keys not in alphabetical order
    🔴 L 11 [C01] Missing key: API_KEY
    🔴 L 12 [C01] Missing key: SECRET_TOKEN
```

## Secret Detection

envlint detects real secrets (not just key names):

- **GitHub PATs**: `ghp_*`, `gho_*`, `github_pat_*`
- **OpenAI keys**: `sk-*`, `sk-proj-*`
- **AWS access keys**: `AKIA*`
- **Slack tokens**: `xox[bpsar]-*`
- **Private keys**: `-----BEGIN PRIVATE KEY-----`
- **High-entropy strings** in password/secret/token fields

It's smart about placeholders — `your-api-key-here`, `CHANGEME`, `${VAR}` are not flagged.

## CI Integration

```yaml
# GitHub Actions
- name: Lint .env files
  run: python envlint.py --check

# With example comparison
- name: Lint .env files
  run: python envlint.py .env --compare .env.example --check
```

## Requirements

- Python 3.9+
- Zero dependencies (stdlib only)

## License

MIT
