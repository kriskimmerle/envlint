# .env.example Best Practices

Guidelines for maintaining a secure and useful `.env.example` file.

## Purpose

`.env.example` serves as:
1. **Template** for new developers setting up the project
2. **Documentation** of required environment variables
3. **Security check** - contains placeholders, never real secrets

## Rules

### ✅ DO

- **Use descriptive placeholders**
  ```bash
  API_KEY=your_api_key_here
  DATABASE_URL=postgresql://user:pass@localhost:5432/dbname
  ```

- **Add comments explaining each variable**
  ```bash
  # OpenAI API key for chat completions (get from platform.openai.com)
  OPENAI_API_KEY=sk-your-key-here
  ```

- **Show the expected format**
  ```bash
  # Comma-separated list of allowed origins
  CORS_ORIGINS=https://example.com,https://www.example.com
  ```

- **Group related variables**
  ```bash
  # Database Configuration
  DB_HOST=localhost
  DB_PORT=5432
  DB_NAME=myapp
  ```

- **Include all required variables**
  Every variable your app reads from `.env` should be in `.env.example`

### ❌ DON'T

- **Never include real values**
  ```bash
  # ❌ WRONG
  API_KEY=sk-proj-abc123realkey456

  # ✅ CORRECT
  API_KEY=your_api_key_here
  ```

- **Don't use generic placeholders**
  ```bash
  # ❌ Not helpful
  DATABASE_URL=xxx

  # ✅ Shows structure
  DATABASE_URL=postgresql://user:password@host:5432/database
  ```

- **Don't skip optional variables**
  Include them with comments:
  ```bash
  # Optional: Enable debug logging (default: false)
  DEBUG=false
  ```

- **Don't commit .env**
  Add to `.gitignore`:
  ```
  .env
  .env.local
  .env.*.local
  ```

## envlint Checks

envlint validates your `.env.example` file against these rules:

### 1. No Real Secrets

Detects actual API keys, passwords, or tokens:
```bash
# ❌ Will fail validation
STRIPE_KEY=sk_live_abc123RealKey456

# ✅ Will pass
STRIPE_KEY=sk_test_your_key_here
```

### 2. Meaningful Placeholders

Flags generic or unhelpful placeholders:
```bash
# ❌ Not descriptive
API_KEY=xxx
PASSWORD=***

# ✅ Clear what to replace
API_KEY=your_api_key_from_provider
PASSWORD=your_secure_password
```

### 3. Comments Present

Recommends comments for complex variables:
```bash
# ⚠️ Missing context
JWT_ALGORITHM=HS256

# ✅ Explained
# JWT signing algorithm (HS256, RS256, ES256)
JWT_ALGORITHM=HS256
```

### 4. Complete Coverage

Compares with actual `.env` usage in code:
```bash
# If your code reads `REDIS_URL` but it's missing from .env.example
# ⚠️ Warning: REDIS_URL is used but not documented
```

## Usage

```bash
# Validate .env.example
envlint .env.example

# Check for missing variables
envlint --check-coverage .env.example

# Compare with actual .env (locally)
envlint --compare .env.example .env
```

## Creating .env from .env.example

```bash
# Copy template
cp .env.example .env

# Edit with real values
nano .env

# Verify (envlint will warn about real secrets if accidentally committed)
envlint .env
```

## Team Workflow

### For New Developers

```bash
# 1. Clone repo
git clone https://github.com/yourorg/project.git

# 2. Create .env from example
cp .env.example .env

# 3. Fill in real values
# Edit .env and replace placeholders with actual credentials

# 4. Verify setup
envlint .env.example  # Should pass
envlint .env  # May warn about real secrets (that's okay for local .env)
```

### For Project Maintainers

```bash
# Add new required variable to .env.example
echo "# New service API key" >> .env.example
echo "NEW_SERVICE_KEY=your_key_here" >> .env.example

# Validate it
envlint .env.example

# Commit
git add .env.example
git commit -m "docs: add NEW_SERVICE_KEY to env template"
```

## Example .env.example

```bash
# Application Settings
NODE_ENV=production
PORT=3000
HOST=0.0.0.0

# Database (PostgreSQL)
DATABASE_URL=postgresql://username:password@localhost:5432/dbname

# Redis Cache
REDIS_URL=redis://localhost:6379/0

# External APIs
# Get your API key from https://platform.openai.com/api-keys
OPENAI_API_KEY=sk-your-openai-api-key

# Get from https://dashboard.stripe.com/apikeys
STRIPE_SECRET_KEY=sk_test_your_stripe_key
STRIPE_PUBLISHABLE_KEY=pk_test_your_publishable_key

# Security
# Generate with: openssl rand -hex 32
SECRET_KEY=your-random-secret-key-min-32-chars
JWT_SECRET=your-jwt-secret

# Email (SMTP)
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=noreply@example.com
SMTP_PASSWORD=your_email_password

# Feature Flags
ENABLE_ANALYTICS=true
ENABLE_EXPERIMENTAL_UI=false

# Monitoring
SENTRY_DSN=https://your-sentry-dsn@sentry.io/project-id
LOG_LEVEL=info  # debug, info, warn, error

# CORS
# Comma-separated allowed origins
ALLOWED_ORIGINS=https://example.com,https://www.example.com
```

## CI/CD

Validate in CI to catch accidental secret commits:

```yaml
# .github/workflows/env-check.yml
name: Environment Check

on: [push, pull_request]

jobs:
  envlint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Validate .env.example
        run: |
          pip install envlint
          envlint .env.example --strict
```

## Security Notes

- `.env` (real values) should **NEVER** be committed
- `.env.example` (placeholders) should be committed
- Use secret managers (Vault, AWS Secrets Manager) for production
- Rotate secrets if accidentally committed (even if later deleted from git)
- Enable GitHub secret scanning to catch leaked keys

## Further Reading

- [The Twelve-Factor App - Config](https://12factor.net/config)
- [OWASP - Sensitive Data Exposure](https://owasp.org/www-project-top-ten/)
- [GitHub - Managing Sensitive Data](https://docs.github.com/en/code-security/secret-scanning)
