"""Compare public HTML after Cloudflare email protection is applied."""
import re
import sys
from pathlib import Path


def restore(match):
    data = bytes.fromhex(match[1])
    return bytes(value ^ data[0] for value in data[1:]).decode()


def original_html(text):
    text = re.sub(r'<script [^>]*src="https://static[.]cloudflareinsights[.]com/beacon[.]min[.]js[^"]*"[^>]*></script>\n?(?=</body>)', '', text)
    text = re.sub(r'/cdn-cgi/l/email-protection#([a-f0-9]+)', lambda m: "mailto:" + restore(m), text)
    text = re.sub(r'<span class="__cf_email__" data-cfemail="([a-f0-9]+)">\[email&#160;protected\]</span>', restore, text)
    return re.sub(r'<script data-cfasync="false" src="/cdn-cgi/scripts/[a-f0-9]+/cloudflare-static/email-decode\.min\.js"></script>', '', text)


if __name__ == "__main__":
    source, live = (Path(arg).read_text(encoding="utf-8") for arg in sys.argv[1:])
    if original_html(live) != source:
        sys.exit("Live HTML differs from the expected release")
