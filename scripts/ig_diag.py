#!/usr/bin/env python3
"""Read-only token diagnostics: prints token owner and granted permission names. Never prints the token."""
import os, sys, json
sys.path.insert(0, os.path.dirname(__file__))
from ig_publish import call, VER  # noqa: E402

fb = f"https://graph.facebook.com/{VER}"
for path, prm in [("me", {"fields": "id,name"}), ("me/permissions", {})]:
    try:
        r = call("GET", f"{fb}/{path}", prm)
        if path == "me/permissions":
            for d in r.get("data", []):
                print(f"PERM {d.get('permission')} {d.get('status')}")
        else:
            print("ME", json.dumps(r, ensure_ascii=False))
    except RuntimeError as e:
        print(f"{path}: XƏTA {e}")

ig = f"https://graph.instagram.com/{VER}"
try:
    print("IG_ME", json.dumps(call("GET", f"{ig}/me", {"fields": "user_id,username"}), ensure_ascii=False))
except RuntimeError as e:
    print(f"ig me: XƏTA {e}")
