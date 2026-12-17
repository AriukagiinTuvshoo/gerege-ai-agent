"""Channel credentials belong to a single configured page."""
import os

import database


def channel_env(page_id, name):
    if str(page_id).startswith("org_"):
        return ""
    owner = database.DEFAULT_PAGE_ID
    if name == "META_PAGE_ACCESS_TOKEN":
        owner = os.getenv("META_PAGE_ID", "").strip() or owner
    if str(page_id or database.DEFAULT_PAGE_ID) != str(owner):
        return ""
    return os.getenv(name, "").strip()
