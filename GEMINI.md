# BABU (`d:\Aria`) Workspace Notes

- **Primary Python Backend:** All active backend Python source code lives under `babu/` (production start command: `python -m babu.bootstrap`).
- **No Root Duplicates:** Keep all Python source modules inside `babu/`; do not duplicate `.py` files in the repository root (`d:\Aria\`).
- **Tests:** Automated tests live in `tests/` (run with `pytest tests/`).
- **Frontend / Web:** Web and API TypeScript workspaces live under `artifacts/` (`babu-web`, `api-server`, `mockup-sandbox`).
- **Mobile:** Mobile workspace lives under `babu-mobile/`.
- **Secrets:** `.env`, `credentials.json`, `token.json`, and `babu/user_profile.json` are gitignored—never commit secrets or tokens.
