"""Who may call which /admin route: ONE table, closed by default (docs/security.md, AuthZ).

Every /admin route names its minimum role here. A route missing from the table is refused for
everyone (403), and tests/unit/test_security.py fails until the table and the routes match.
Roles include the rights of the roles below them: superadmin > admin > editor.

  editor      content: articles, products, artists, categories, tags, authors, files, the
              dashboard and the Cloudflare visit history
  admin       + contact messages, site settings, redirects
  superadmin  + admin users, the audit log
"""

from app.service.auth import ADMIN, ANONYMOUS, EDITOR, SUPERADMIN

PREFIX = "/admin"
TAXONOMIES = ("categories", "tags", "authors", "artists")


def _taxonomy_rules() -> dict[tuple[str, str], str]:
    rules: dict[tuple[str, str], str] = {}
    for kind in TAXONOMIES:
        base = f"{PREFIX}/{kind}"
        rules[("GET", base)] = EDITOR
        rules[("POST", base)] = EDITOR
        rules[("GET", base + "/{slug}/edit")] = EDITOR
        rules[("POST", base + "/{slug}")] = EDITOR
        rules[("POST", base + "/{slug}/delete")] = EDITOR
    return rules


RULES: dict[tuple[str, str], str] = {
    # signing in (no session yet; POSTs carry the signed double-submit CSRF token)
    ("GET", f"{PREFIX}/login"): ANONYMOUS,
    ("GET", f"{PREFIX}/auth/google/start"): ANONYMOUS,
    ("GET", f"{PREFIX}/auth/google/callback"): ANONYMOUS,
    ("POST", f"{PREFIX}/auth/dev-login"): ANONYMOUS,
    ("POST", f"{PREFIX}/logout"): EDITOR,
    # content
    ("GET", PREFIX): EDITOR,
    ("GET", f"{PREFIX}/cloudflare"): EDITOR,  # spec 0002: kept Cloudflare numbers
    ("GET", f"{PREFIX}/articles"): EDITOR,
    ("GET", f"{PREFIX}/articles/new"): EDITOR,
    ("POST", f"{PREFIX}/articles"): EDITOR,
    ("POST", f"{PREFIX}/articles/import"): EDITOR,
    ("GET", f"{PREFIX}/articles/{{slug}}/edit"): EDITOR,
    ("POST", f"{PREFIX}/articles/{{slug}}"): EDITOR,
    ("POST", f"{PREFIX}/articles/{{slug}}/delete"): EDITOR,
    # spec 0003: the product catalogue
    ("GET", f"{PREFIX}/products"): EDITOR,
    ("GET", f"{PREFIX}/products/new"): EDITOR,
    ("POST", f"{PREFIX}/products"): EDITOR,
    ("GET", f"{PREFIX}/products/{{slug}}/edit"): EDITOR,
    ("POST", f"{PREFIX}/products/{{slug}}"): EDITOR,
    ("POST", f"{PREFIX}/products/{{slug}}/delete"): EDITOR,
    **_taxonomy_rules(),
    # site
    ("GET", f"{PREFIX}/messages"): ADMIN,
    ("GET", f"{PREFIX}/messages/{{message_id}}"): ADMIN,
    ("POST", f"{PREFIX}/messages/{{message_id}}/status"): ADMIN,
    ("POST", f"{PREFIX}/messages/{{message_id}}/delete"): ADMIN,
    ("GET", f"{PREFIX}/settings"): ADMIN,
    ("POST", f"{PREFIX}/settings"): ADMIN,
    ("POST", f"{PREFIX}/settings/delete"): ADMIN,
    ("GET", f"{PREFIX}/redirects"): ADMIN,
    ("POST", f"{PREFIX}/redirects"): ADMIN,
    ("POST", f"{PREFIX}/redirects/{{redirect_id}}/delete"): ADMIN,
    # people
    ("GET", f"{PREFIX}/users"): SUPERADMIN,
    ("POST", f"{PREFIX}/users"): SUPERADMIN,
    ("POST", f"{PREFIX}/users/{{user_id}}"): SUPERADMIN,
    ("POST", f"{PREFIX}/users/{{user_id}}/delete"): SUPERADMIN,
    ("GET", f"{PREFIX}/audit"): SUPERADMIN,
}


def rule_for(method: str, path_template: str) -> str | None:
    """The minimum role of a route, or None: not declared, so nobody may call it."""
    return RULES.get((method.upper(), path_template))
