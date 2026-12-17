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

# Last 45 own posts (read-only): timestamp, type, likes, comments, caption start
try:
    uid = os.environ.get("IG_USER_ID", "").strip() or "17841425341415868"
    r = call("GET", f"{fb}/{uid}/media", {"fields": "timestamp,media_product_type,like_count,comments_count,caption", "limit": 100})
    for m in r.get("data", []):
        c = (m.get("caption") or "").replace("\n", " ")[:90]
        print(f"OWN {m['timestamp'][:16]} {m.get('media_product_type')} like={m.get('like_count')} com={m.get('comments_count')} | {c}")
except RuntimeError as e:
    print(f"own media: XƏTA {e}")

# Comments on own posts of the last 3 days (read-only): text, author, time, existing replies
try:
    import datetime as _dt
    cut = (_dt.datetime.utcnow() - _dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
    r = call("GET", f"{fb}/{uid}/media", {"fields": "id,timestamp,comments_count,caption", "limit": 40})
    for m in r.get("data", []):
        if m["timestamp"][:16] < cut or not m.get("comments_count"):
            continue
        cap = (m.get("caption") or "").split("\n")[0][:70]
        cs = call("GET", f"{fb}/{m['id']}/comments", {"fields": "id,text,timestamp,username,replies{text,username}"})
        for c in cs.get("data", []):
            print(f"COMMENT media={m['id']} cid={c['id']} {c.get('timestamp','')[:16]} @{c.get('username')} | {c.get('text','')} || post: {cap}")
            for rp in (c.get("replies") or {}).get("data", []):
                print(f"  REPLY @{rp.get('username')} | {rp.get('text','')}")
except RuntimeError as e:
    print(f"comments: XƏTA {e}")
