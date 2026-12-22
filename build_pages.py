"""Build only the public Gerege pages. Run from the repository root."""
import os
from pathlib import Path
import sys
from core.public_policies import render_policy

ORIGIN = os.getenv("GEREGE_APP_ORIGIN", "https://app.geregechat.com").rstrip("/")
POLICIES = ("/privacy", "/terms", "/data-deletion")
ROUTES = ("/login", "/signup", "/dashboard", "/admin", "/billing")


def build(output):
    home = Path("static/sales.html").read_text(encoding="utf-8")
    for route in (*POLICIES, "/signup", "/dashboard"):
        if f'href="{route}"' not in home:
            raise ValueError(f"Missing public link: {route}")
    pages = {
        "index.html": home,
        "404.html": '<!doctype html><html lang="mn"><meta charset="utf-8"><title>404 · Gerege AI</title>'
                    '<h1>Хуудас олдсонгүй</h1><a href="/">Нүүр рүү буцах</a></html>',
        "_headers": ("/*\n  X-Content-Type-Options: nosniff\n  X-Frame-Options: DENY\n"
                     "  Referrer-Policy: strict-origin-when-cross-origin\n"
                     "  Permissions-Policy: camera=(), microphone=(), geolocation=()\n"),
        "_redirects": "".join(f"{path} {ORIGIN}{path} 302\n" for path in ROUTES) + "/sales/demo / 302\n",
    }
    for path in POLICIES:
        html = render_policy(path).replace('<nav><a href="/signup">', '<nav><a href="/">', 1)
        if "<h1>" not in html or "mailto:" not in html:
            raise ValueError(f"Incomplete policy: {path}")
        pages[path[1:] + ".html"] = html
    output.mkdir(exist_ok=False)
    for name, content in pages.items():
        (output / name).write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
