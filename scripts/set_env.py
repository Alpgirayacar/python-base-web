"""Write settings into the repository's .env. Standard library only.

Run from the repository root (any Python 3.9+):

    python scripts/set_env.py --security       # SESSION_SECRET + VIEW_SALT (random)
    python scripts/set_env.py --google         # GOOGLE_CLIENT_ID + GOOGLE_CLIENT_SECRET (asked)
    python scripts/set_env.py --turnstile      # TURNSTILE_SITE_KEY + TURNSTILE_SECRET_KEY (asked)
    python scripts/set_env.py --cloudflare     # Cloudflare Web Analytics token, account, site tag
    python3 scripts/set_env.py --server        # PYWEB_DB_PASSWORD on the server (random)
    python scripts/set_env.py KEY=value KEY2   # any key; a key without a value is asked

A line for the key is replaced, or added at the end; every other line stays as it was. Secrets
(SECRET, PASSWORD, SALT, TOKEN in the name) are asked without echo and NEVER printed: the summary
shows only the key names. SESSION_SECRET also signs the CSRF tokens, so --security renews both.
Running --security again makes new values: open admin sessions keep working (they are rows in the
database), but forms opened before the restart must be reloaded.
"""

from __future__ import annotations

import argparse
import getpass
import re
import secrets
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")
GENERATED_BYTES = 48

PRESETS: dict[str, list[tuple[str, str | None]]] = {
    # key, fixed value (None: ask)
    "google": [("GOOGLE_CLIENT_ID", None), ("GOOGLE_CLIENT_SECRET", None)],
    "turnstile": [("TURNSTILE_SITE_KEY", None), ("TURNSTILE_SECRET_KEY", None)],
    "cloudflare": [
        ("CLOUDFLARE_API_TOKEN", None),
        ("CLOUDFLARE_ACCOUNT_ID", None),
        ("CLOUDFLARE_WEB_ANALYTICS_SITE_TAG", None),
    ],
}
PROMPTS = {
    "GOOGLE_CLIENT_ID": "Google OAuth Client ID (...apps.googleusercontent.com)",
    "GOOGLE_CLIENT_SECRET": "Google OAuth Client secret (ekranda gorunmez)",
    "TURNSTILE_SITE_KEY": "Turnstile site key",
    "TURNSTILE_SECRET_KEY": "Turnstile secret key (ekranda gorunmez)",
    "CLOUDFLARE_API_TOKEN": "Cloudflare API token, Account Analytics: Read (ekranda gorunmez)",
    "CLOUDFLARE_ACCOUNT_ID": "Cloudflare Account ID (32 karakter)",
    "CLOUDFLARE_WEB_ANALYTICS_SITE_TAG": "Web Analytics site tag (32 karakter)",
}
# Made here, never asked and never printed.
SECURITY_GENERATED = ("SESSION_SECRET", "VIEW_SALT")
# docs/deployment.md: the server's own database password, made once on the server.
SERVER_GENERATED = ("PYWEB_DB_PASSWORD",)


def is_secret(key: str) -> bool:
    return any(word in key for word in ("PASSWORD", "SECRET", "TOKEN", "SALT", "API_KEY"))


def ask(key: str) -> str:
    prompt = PROMPTS.get(key, key) + ": "
    value = getpass.getpass(prompt) if is_secret(key) else input(prompt)
    return value.strip()


def update_env(path: Path, values: dict[str, str]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    kept = [line for line in lines if line.split("=", 1)[0].strip() not in values]
    kept += [f"{key}={value}" for key, value in values.items()]
    path.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None, env_file: Path = ENV_FILE) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    for name in PRESETS:
        parser.add_argument(f"--{name}", action="store_true", help=f"the {name} settings")
    parser.add_argument(
        "--security", action="store_true", help="new random SESSION_SECRET and VIEW_SALT"
    )
    parser.add_argument(
        "--server", action="store_true", help="new random PYWEB_DB_PASSWORD (docs/deployment.md)"
    )
    parser.add_argument("pairs", nargs="*", help="KEY=value, or KEY to be asked")
    args = parser.parse_args(argv)

    wanted: list[tuple[str, str | None]] = []
    for name, keys in PRESETS.items():
        if getattr(args, name):
            wanted += keys
    for pair in args.pairs:
        key, sep, value = pair.partition("=")
        wanted.append((key.strip(), value if sep else None))
    if args.security:
        wanted += [(key, secrets.token_urlsafe(GENERATED_BYTES)) for key in SECURITY_GENERATED]
    if args.server:
        # Hex: safe inside a database URL.
        wanted += [(key, secrets.token_hex(24)) for key in SERVER_GENERATED]
    if not wanted:
        parser.print_help()
        return 1

    values: dict[str, str] = {}
    for key, value in wanted:
        if not KEY.match(key):
            print(f"Gecersiz anahtar: {key}")
            return 1
        value = ask(key) if value is None else value.strip()
        if not value:
            print(f"{key} bos birakildi; hicbir sey yazilmadi.")
            return 1
        values[key] = value

    update_env(env_file, values)
    for key, value in values.items():
        print(f"  {key}={'********' if is_secret(key) else value}")
    print(f"{env_file} guncellendi. Gecerli olmasi icin: docker compose up -d")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
