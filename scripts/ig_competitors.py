#!/usr/bin/env python3
"""Read-only: public stats of other Instagram business/creator accounts via business_discovery.
Prints aggregates only. Never prints the token."""
import os, sys, json, re, collections, statistics
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
sys.path.insert(0, os.path.dirname(__file__))
from ig_publish import call, VER, DEFAULT_IG_USER_ID  # noqa: E402

BAKU = ZoneInfo("Asia/Baku")
fb = f"https://graph.facebook.com/{VER}"
uid = os.environ.get("IG_USER_ID", "").strip() or DEFAULT_IG_USER_ID
handles = (os.environ.get("HANDLES") or "").split()
MF = "caption,comments_count,like_count,media_type,media_product_type,timestamp"
for h in handles:
    fields = f"business_discovery.username({h}){{username,name,biography,followers_count,media_count,media.limit(60){{{MF}}}}}"
    try:
        r = call("GET", f"{fb}/{uid}", {"fields": fields})["business_discovery"]
    except Exception as e:
        print(f"\n### @{h}: XƏTA {str(e)[:160]}")
        continue
    media = r.get("media", {}).get("data", [])
    print(f"\n### @{r.get('username')} | {r.get('name')} | followers {r.get('followers_count')} | media {r.get('media_count')}")
    print("bio:", (r.get("biography") or "").replace("\n", " ")[:160])
    if not media:
        continue
    ts = [datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00")) for m in media]
    span_d = max((max(ts) - min(ts)).total_seconds() / 86400, 0.01)
    print(f"son {len(media)} post {span_d:.1f} gündə → {len(media)/span_d:.1f} post/gün")
    by = collections.defaultdict(list)
    for m in media:
        by[m.get("media_product_type") or m.get("media_type")].append(m)
    for k, v in by.items():
        likes = [m.get("like_count") for m in v if m.get("like_count") is not None]
        com = [m.get("comments_count", 0) for m in v]
        print(f"  {k}: {len(v)} | med like {statistics.median(likes) if likes else 'gizli'} | ort şərh {sum(com)/len(com):.1f}")
    hrs = collections.Counter(t.astimezone(BAKU).hour for t in ts)
    print("  saatlar (Bakı):", " ".join(f"{h}:{c}" for h, c in sorted(hrs.items())))
    caps = [m.get("caption") or "" for m in media]
    print(f"  caption orta uzunluq {sum(map(len, caps))//len(caps)} simvol | ort hashtag {sum(len(re.findall(r'#\\w+', c)) for c in caps)/len(caps):.1f}")
    top = sorted(media, key=lambda m: (m.get("like_count") or 0) + 3 * m.get("comments_count", 0), reverse=True)[:6]
    for m in top:
        c = (m.get("caption") or "").replace("\n", " ")[:140]
        print(f"  TOP {m.get('media_product_type')} like={m.get('like_count')} şərh={m.get('comments_count')} | {c}")
    low = sorted(media, key=lambda m: (m.get("like_count") or 0))[:2]
    for m in low:
        c = (m.get("caption") or "").replace("\n", " ")[:100]
        print(f"  LOW {m.get('media_product_type')} like={m.get('like_count')} | {c}")
