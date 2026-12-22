#!/usr/bin/env python3
"""Publish due PİKSEL carousels from queue/*.json to Instagram via the Graph API.

Queue item: {"id","publish_at" (ISO, Asia/Baku),"caption","images":[https URLs],"status":"pending"}
  optional "type": "carousel" (default; 2-10 images), "reel" (+ "video": mp4 URL, optional "cover"),
  "story" (one image, no caption; Stories are not in /media, so no caption duplicate check).
On success: status="published", ig_media_id, published_at. On failure: status="error", error.
At most MAX_PER_RUN posts per run, oldest first. The token is read from IG_ACCESS_TOKEN and is
never printed. DRY_RUN=1 creates the containers and waits for FINISHED but does not publish and
does not change the queue. ONLY_ID=<id> limits the run to one queue item (ignores publish_at).
"""
import glob
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

BAKU = ZoneInfo("Asia/Baku")
VER = os.environ.get("GRAPH_VERSION") or "v27.0"
TOKEN = os.environ.get("IG_ACCESS_TOKEN", "")
MAX_PER_RUN = int(os.environ.get("MAX_PER_RUN") or 4)
DRY = os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes")
ONLY = os.environ.get("ONLY_ID", "").strip()
REPLACE = os.environ.get("REPLACE", "").lower() in ("1", "true", "yes")  # with ONLY_ID: delete the old IG post, repost the queue item
DEFAULT_IG_USER_ID = "17841425341415868"  # @pixelpressaz (shown in the Meta app, 2026-11-11)
KEEP_DAYS = 3  # published ig/<date>/ images older than this are removed from the tree


def scrub(s):
    s = str(s)
    if TOKEN:
        s = s.replace(TOKEN, "***")
    return re.sub(r"access_token=[^&\s\"']+", "access_token=***", s)


def call(method, url, params=None):
    params = dict(params or {})
    params["access_token"] = TOKEN
    data = urllib.parse.urlencode(params).encode()
    if method in ("GET", "DELETE"):
        req = urllib.request.Request(url + "?" + data.decode(), method=method)
    else:
        req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(body).get("error", {})
            msg = f"HTTP {e.code}: {err.get('message')} (type={err.get('type')}, code={err.get('code')}, sub={err.get('error_subcode')})"
        except Exception:
            msg = f"HTTP {e.code}: {body[:300]}"
        raise RuntimeError(scrub(msg)) from None
    except urllib.error.URLError as e:
        raise RuntimeError(scrub(f"network error: {e.reason}")) from None


def find_user():
    """Return (base_url, ig_user_id)."""
    uid = os.environ.get("IG_USER_ID", "").strip() or DEFAULT_IG_USER_ID
    fb = f"https://graph.facebook.com/{VER}"
    errs = []
    if TOKEN.startswith("IGAA"):
        # Instagram-login token: only graph.instagram.com accepts it
        ig = f"https://graph.instagram.com/{VER}"
        me = call("GET", f"{ig}/me", {"fields": "user_id,username"})
        print(f"IG user via Instagram Login: @{me.get('username')} {me.get('user_id')}")
        return ig, str(me["user_id"])
    if uid:
        try:
            me = call("GET", f"{fb}/{uid}", {"fields": "id,username"})
            print(f"IG user: @{me.get('username')} {me.get('id')}")
            return fb, uid
        except RuntimeError as e:
            errs.append(f"graph.facebook.com/{uid}: {e}")
        # Instagram-login token (IGAA...) does not work on graph.facebook.com
        ig = f"https://graph.instagram.com/{VER}"
        try:
            me = call("GET", f"{ig}/me", {"fields": "user_id,username"})
            if me.get("user_id"):
                print(f"IG user via Instagram Login: @{me.get('username')} {me['user_id']}")
                return ig, str(me["user_id"])
        except RuntimeError as e:
            errs.append(f"graph.instagram.com/me: {e}")
        raise RuntimeError("could not reach the Instagram user; " + " | ".join(errs))
    try:
        pages = call("GET", f"{fb}/me/accounts", {"fields": "name,instagram_business_account"})
        for p in pages.get("data", []):
            iba = p.get("instagram_business_account")
            if iba and iba.get("id"):
                print(f"IG user found via Facebook page '{p.get('name')}': {iba['id']}")
                return fb, iba["id"]
        errs.append("/me/accounts returned no page with instagram_business_account")
    except RuntimeError as e:
        errs.append(f"/me/accounts: {e}")
    # System-user token (Unified login / business portfolio): look through the token's businesses
    try:
        biz = call("GET", f"{fb}/me/businesses", {"fields": "id,name"})
        for b in biz.get("data", []):
            for edge in ("owned_instagram_accounts", "instagram_business_accounts", "instagram_accounts"):
                try:
                    r = call("GET", f"{fb}/{b['id']}/{edge}", {"fields": "id,username"})
                except RuntimeError as e:
                    errs.append(f"{edge}: {e}")
                    continue
                for a in r.get("data", []):
                    if a.get("id"):
                        print(f"IG user found via business '{b.get('name')}' ({edge}): @{a.get('username')} {a['id']}")
                        return fb, a["id"]
        errs.append("/me/businesses: no Instagram account found")
    except RuntimeError as e:
        errs.append(f"/me/businesses: {e}")
    # Fallback: token from "Instagram API with Instagram Login"
    ig = f"https://graph.instagram.com/{VER}"
    try:
        me = call("GET", f"{ig}/me", {"fields": "user_id,username"})
        if me.get("user_id"):
            print(f"IG user found via Instagram Login: @{me.get('username')} {me['user_id']}")
            return ig, str(me["user_id"])
    except RuntimeError as e:
        errs.append(f"graph.instagram.com/me: {e}")
    raise RuntimeError("could not find the Instagram user id; " + " | ".join(errs))


def wait_finished(base, cid, limit=180):
    t0 = time.time()
    while True:
        st = call("GET", f"{base}/{cid}", {"fields": "status_code,status"})
        code = st.get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"container {cid} {code}: {st.get('status')}")
        if time.time() - t0 > limit:
            raise RuntimeError(f"container {cid} not FINISHED after {limit}s (last {code})")
        time.sleep(5)


def create_collab(base, uid, params, item):
    """T41 (Dəli olsun D14): queue item "collab": ["handle", ...] -> collaborators on the container.
    If the API refuses it, the post goes out without collaborators ("collab refused" in the log)."""
    collab = [h.lstrip("@") for h in (item.get("collab") or []) if h]
    if collab:
        try:
            c = call("POST", f"{base}/{uid}/media", dict(params, collaborators=json.dumps(collab[:3])))
            print(f"  collab container created ({len(collab[:3])} collaborator(s))")
            return c
        except RuntimeError as e:
            print(f"  collab refused, retrying without: {str(e)[:120]}")
    return call("POST", f"{base}/{uid}/media", params)


def publish(base, uid, item):
    kind = item.get("type", "carousel")
    if kind == "story":
        c = call("POST", f"{base}/{uid}/media", {"media_type": "STORIES", "image_url": item["images"][0]})
        wait_finished(base, c["id"])
        if DRY:
            print(f"  DRY_RUN: story container {c['id']} FINISHED, not published")
        return None if DRY else call("POST", f"{base}/{uid}/media_publish", {"creation_id": c["id"]})["id"]
    if kind == "reel":
        params = {"media_type": "REELS", "video_url": item["video"], "caption": item["caption"], "share_to_feed": "true"}
        if item.get("cover"):
            params["cover_url"] = item["cover"]
        c = None
        if item.get("trial"):  # T31: trial Reel, shown to non-followers first; dropped if the API refuses it
            try:
                tp = {k: v for k, v in params.items() if k != "share_to_feed"}
                c = call("POST", f"{base}/{uid}/media", dict(tp, trial_params=json.dumps({"graduation_strategy": "SS_PERFORMANCE"})))
                print("  trial reel container created")
            except RuntimeError as e:
                print(f"  trial refused, retrying without: {str(e)[:120]}")
        if c is None and item.get("audio_name"):  # T43: name the original audio so its page leads back to the series
            try:
                c = create_collab(base, uid, dict(params, audio_name=item["audio_name"][:60]), item)
                print("  audio_name set")
            except RuntimeError as e:
                print(f"  audio_name refused, retrying without: {str(e)[:120]}")
        if c is None:
            c = create_collab(base, uid, params, item)
        wait_finished(base, c["id"], limit=480)
        if DRY:
            print(f"  DRY_RUN: reel container {c['id']} FINISHED, not published")
            return None
        return call("POST", f"{base}/{uid}/media_publish", {"creation_id": c["id"]})["id"]
    children = []
    alt = item.get("alt")  # T26: alt text helps Instagram search; dropped if the API refuses it
    for url in item["images"]:
        p = {"image_url": url, "is_carousel_item": "true"}
        if alt:
            try:
                c = call("POST", f"{base}/{uid}/media", dict(p, alt_text=alt))
            except RuntimeError as e:
                print(f"  alt_text refused, retrying without: {str(e)[:120]}")
                alt = None
                c = call("POST", f"{base}/{uid}/media", p)
        else:
            c = call("POST", f"{base}/{uid}/media", p)
        children.append(c["id"])
    for cid in children:
        wait_finished(base, cid)
    car = create_collab(base, uid, {"media_type": "CAROUSEL", "children": ",".join(children), "caption": item["caption"]}, item)
    wait_finished(base, car["id"])
    if DRY:
        print(f"  DRY_RUN: carousel container {car['id']} FINISHED, not published")
        return None
    res = call("POST", f"{base}/{uid}/media_publish", {"creation_id": car["id"]})
    return res["id"]


def key(caption):
    """First line of a caption, normalized, to spot posts already on the account."""
    line = (caption or "").strip().split("\n", 1)[0]
    return re.sub(r"\W+", "", line.lower())[:50]


def existing_keys(base, uid):
    keys, url, params = set(), f"{base}/{uid}/media", {"fields": "caption,timestamp", "limit": "100"}
    for _ in range(3):  # last ~300 posts
        r = call("GET", url, params)
        for m in r.get("data", []):
            k = key(m.get("caption"))
            if k:
                keys.add(k)
        nxt = r.get("paging", {}).get("next")
        if not nxt:
            break
        u = urllib.parse.urlparse(nxt)
        url = f"{u.scheme}://{u.netloc}{u.path}"
        params = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items() if k != "access_token"}
    return keys


def parse_t(s):
    t = datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=BAKU)


def cleanup(now):
    """Remove images of posts published more than KEEP_DAYS ago (Pages size limit)."""
    removed = 0
    for qf in glob.glob("queue/*.json"):
        for it in json.load(open(qf, encoding="utf-8")):
            if it.get("status") != "published" or not it.get("published_at"):
                continue
            if now - parse_t(it["published_at"]) < timedelta(days=KEEP_DAYS):
                continue
            for u in it.get("images", []) + [it.get("video") or "", it.get("cover") or ""]:
                p = u.split(".github.io/", 1)[-1]
                if u and p.startswith("ig/") and os.path.exists(p):
                    os.remove(p)
                    removed += 1
    if removed:
        print(f"cleanup: removed {removed} old published images")


def open_now(pub, now):
    """Dəli olsun T14 (2026-12-10): publish only 08:00-23:00 Baku. A post that fell due
    outside that window waits until 08:30; nothing is skipped or dropped."""
    t = now.astimezone(BAKU)
    if not (8 <= t.hour < 23):
        return False
    p = pub.astimezone(BAKU)
    night = not (8 <= p.hour < 23) or p.date() < t.date()
    return not night or (t.hour, t.minute) >= (8, 30)


def main():
    now = datetime.now(BAKU)
    due = []  # (publish_at, file, index)
    queues = {}
    for qf in sorted(glob.glob("queue/*.json")):
        items = json.load(open(qf, encoding="utf-8"))
        queues[qf] = items
        for i, it in enumerate(items):
            if ONLY:
                if it.get("id") == ONLY:
                    due.append((parse_t(it["publish_at"]), qf, i))
            elif it.get("status") == "pending" and parse_t(it["publish_at"]) <= now and open_now(parse_t(it["publish_at"]), now):
                due.append((parse_t(it["publish_at"]), qf, i))
    # Reels first among due posts, then oldest first (Dəli olsun D1-T6, 2026-12-08); nothing is dropped
    due.sort(key=lambda d: (queues[d[1]][d[2]].get("type") != "reel", d[0]))
    print(f"{now.isoformat(timespec='minutes')} Baku: {len(due)} post(s) due, Graph {VER}, dry_run={DRY}")
    if not due:
        if not DRY:
            cleanup(now)
        return 0
    if not TOKEN:
        print("ERROR: secret IG_ACCESS_TOKEN is not set; due posts stay pending")
        return 1
    try:
        base, uid = find_user()
    except RuntimeError as e:
        print(f"ERROR: {scrub(e)}")
        return 1
    try:
        seen = existing_keys(base, uid)
        print(f"{len(seen)} existing posts checked for duplicates")
    except RuntimeError as e:
        print(f"ERROR reading existing posts, stopping to avoid duplicates: {scrub(e)}")
        return 1
    if REPLACE and ONLY and due:
        _, qf, i = due[0]
        it = queues[qf][i]
        old_id = it.get("ig_media_id")
        if old_id:
            try:
                r = call("DELETE", f"{base}/{old_id}")
                print(f"deleted old post {old_id}: {r}")
            except RuntimeError as e:
                print(f"ERROR: could not delete old post {old_id}: {scrub(e)}; not reposting")
                return 1
    changed = set()
    fails = 0
    done = 0
    for _, qf, i in due:
        if done >= MAX_PER_RUN:
            break
        it = queues[qf][i]
        print(f"- {it['id']} (publish_at {it['publish_at']})")
        if it.get("type") != "story" and key(it["caption"]) in seen and not ONLY:
            print("  already on Instagram, skipped")
            if not DRY:
                it.update(status="skipped_duplicate")
                changed.add(qf)
            continue
        done += 1
        try:
            mid = publish(base, uid, it)
            if mid:
                if it.get("type") != "story":
                    seen.add(key(it["caption"]))
                it.update(status="published", ig_media_id=mid,
                          published_at=datetime.now(BAKU).isoformat(timespec="seconds"))
                it.pop("error", None)
                changed.add(qf)
                print(f"  published: {mid}")
        except Exception as e:
            fails += 1
            msg = scrub(e)
            print(f"  ERROR: {msg}")
            if not DRY:
                it.update(status="error", error=msg[:500])
                changed.add(qf)
    if not DRY:
        for qf in changed:
            with open(qf, "w", encoding="utf-8") as f:
                json.dump(queues[qf], f, ensure_ascii=False, indent=1)
                f.write("\n")
        cleanup(now)
    return 1 if DRY and fails else 0


if __name__ == "__main__":
    sys.exit(main())
