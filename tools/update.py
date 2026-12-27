#!/usr/bin/env python3
"""Weekly update for the Jersey homes app.

Reads Places.je (rentals), adds new homes to data/homes.json, keeps each home's
asking-price history and status (under offer / let), and saves a copy of each
home's description (data/details/<id>.json) and up to 8 photos (at least 4 indoor where the advert has them) (photos/<id>/N.jpg),
so the record survives after the advert is taken down.

It does NOT judge whether a home suits the family, and it does not guess the location
of homes whose agent hid the address: it lists those in the report for Claude to handle.

Usage:  python3 tools/update.py [--days 8] [--max-details 40] [--dry-run]
Prints a JSON report on stdout. Needs network access to places.je, cdn.places.je and
utility.arcgis.com.
"""
import argparse, datetime as dt, html, io, json, os, re, sys, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOMES = os.path.join(ROOT, "data", "homes.json")
USER = os.path.join(ROOT, "data", "user.json")
DETAILS = os.path.join(ROOT, "data", "details")
PHOTOS = os.path.join(ROOT, "photos")
UA = {"User-Agent": "Mozilla/5.0 (family homes tracker)", "Accept": "application/json"}

CATCH = "https://utility.arcgis.com/usrsvcs/servers/da337ccbc1804fb0b4226bcbceb028a8/rest/services/Jersey_Mapping/School_Catchments/FeatureServer/0/query"
POSTCODE = "https://utility.arcgis.com/usrsvcs/servers/ed1e0c850c564dbaa578ed88c22699e4/rest/services/SOJ_Utilities/Postcode_Centroids/FeatureServer/0/query"
PREF = {"La Moye", "St Lawrence", "St Peter", "St Mary", "Trinity", "St Martin", "St John", "Grouville", "Les Landes", "Mont Nicolle", "d'Auvergne"}
CHECK = {"St Clement", "St Saviour", "Grands Vaux", "Bel Royal"}
NICE = {"St John": "St John's", "St Peter": "St Peter's", "St Mary": "St Mary's", "St Martin": "St Martin's",
        "St Clement": "St Clement's", "St Saviour": "St Saviour's", "St Luke": "St Luke's", "Samares": "Samarès"}
PARK_YES = re.compile(r"driveway|garage|carport|car port|parking (space|spaces|bay|for (one|two|three|four|\d|several|a))|(allocated|designated|private|secure|underground|undercover|covered|off[- ]road|on[- ]site|residents'?|tandem|ample) parking|parking (is )?included|with parking|parking: ?\d", re.I)
PARK_NO = re.compile(r"no (on[- ]site |allocated |off[- ]road )?parking|not come with parking|without parking|not have allocated parking|parking (is )?not (mentioned|included|available)|parking[^.]{0,40}on request|roadside parking only|public (car )?park(ing)? only", re.I)


def get(url, binary=False, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA if not binary else {"User-Agent": UA["User-Agent"]})
            with urllib.request.urlopen(req, timeout=40) as r:
                data = r.read()
            return data if binary else json.loads(data.decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if i == tries - 1:
                raise
        except Exception:
            if i == tries - 1:
                raise
        time.sleep(2 * (i + 1))


def today():
    return dt.date.today().isoformat()


def key(s):
    import unicodedata
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"\(.*?\)", "", s)
    s = re.sub(r"'s\b", "", s)
    return re.sub(r"[^a-z]", "", s.lower())


def text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h or ""))).strip()


def search_all():
    out, page = {}, 1
    while page <= 80:
        r = get("https://places.je/api/search/properties?listingType=rent&page=%d" % page)
        rows = (r or {}).get("data") or []
        if not rows:
            break
        for x in rows:
            out[str(x.get("id"))] = x
        page += 1
        time.sleep(0.3)
    return out


def detail(pid):
    r = get("https://places.je/api/v1/properties/%s" % pid)
    if not r:
        return None
    return r.get("data", r)


def last_status(d):
    h = d.get("status_history") or []
    return (h[-1].get("status") if h else d.get("status")) or "published", (h[-1].get("from", "")[:10] if h else "")


def catchment(lat, lng):
    q = urllib.parse.urlencode({"geometry": "%s,%s" % (lng, lat), "geometryType": "esriGeometryPoint", "inSR": "4326",
                                "spatialRel": "esriSpatialRelIntersects", "outFields": "PRIMARYSCH", "returnGeometry": "false", "f": "json"})
    r = get(CATCH + "?" + q) or {}
    f = r.get("features") or []
    return f[0]["attributes"]["PRIMARYSCH"] if f else None


def postcode_centre(pc):
    pc = re.sub(r"\s+", " ", (pc or "").strip().upper())
    if not re.match(r"^JE\d \d[A-Z]{2}$", pc):
        return None
    q = urllib.parse.urlencode({"where": "Postcode='%s'" % pc, "outFields": "Postcode,Latitude,Longitude", "returnGeometry": "false", "f": "json"})
    r = get(POSTCODE + "?" + q) or {}
    f = r.get("features") or []
    if not f:
        return None
    a = f[0]["attributes"]
    return float(a["Latitude"]), float(a["Longitude"])


def group(school, user_groups):
    g = user_groups.get(key(school))
    if g:
        return g
    return "Preferred" if school in PREF else "Check" if school in CHECK else "Weaker (town)"


def clean_history(d, current):
    pts = sorted([[p.get("from_date"), p.get("price")] for p in (d.get("price_history") or []) if p.get("price")])
    if pts:
        mx = max(p[1] for p in pts)
        pts = [p for p in pts if p[1] >= 0.5 * mx]  # drop weekly-price typos
    out = []
    for p in pts:
        if not out or out[-1][1] != p[1]:
            out.append(p)
    if current and (not out or out[-1][1] != current):
        out.append([today(), current])
    return out


# ---- photo choice: a rough colour test, so an odd photo can be misjudged
def outdoor_score(im):
    """0..1-ish: how much sky (top) and greenery a photo shows. Floor plans return -1."""
    t = im.convert("RGB").resize((48, 32)).convert("HSV"); b = t.tobytes(); px = list(zip(b[0::3], b[1::3], b[2::3])); n = len(px)
    if sum(1 for h, s, v in px if v > 235 and s < 20) > 0.6 * n: return -1
    sky = sum(1 for i, (h, s, v) in enumerate(px) if i < n * 0.4 and 125 <= h <= 180 and s > 28 and v > 110) / (n * 0.4)
    green = sum(1 for h, s, v in px if 38 <= h <= 115 and s > 45 and v > 30) / n
    return 0.7 * sky + 1.3 * green


def choose(scores, total=8, inside=4):
    """Indexes to keep: the lead photo, a couple of outdoor shots, and the rest (at least `inside`) from indoors, spread over the gallery."""
    ok = [i for i, s in enumerate(scores) if s >= 0]
    if len(ok) <= total: return ok
    out = [i for i in ok if scores[i] >= 0.22]; ins = sorted((i for i in ok if scores[i] < 0.22), key=lambda i: i)
    keep = [ok[0]]
    keep += [i for i in out if i not in keep][:2]
    want = total - len(keep); pool = [i for i in ins if i not in keep]
    if len(pool) > want: pool = [pool[round(k * (len(pool) - 1) / (want - 1))] for k in range(want)]
    keep += pool
    keep += [i for i in out if i not in keep][:total - len(keep)]
    return sorted(keep)


def set_off_market(h, since):
    """Record when a home went under offer / was let, and how many days after first being listed."""
    h["statusDate"] = since or h.get("statusDate") or today()
    try:
        n = (dt.date.fromisoformat(h["statusDate"]) - dt.date.fromisoformat(h["listed"])).days
    except (KeyError, TypeError, ValueError):
        n = -1
    if n >= 0:
        h["daysOnMarket"] = n
    else:
        h.pop("daysOnMarket", None)


def save_details(pid, d, max_photos, dry):
    os.makedirs(DETAILS, exist_ok=True)
    photos = sorted(((d.get("media") or {}).get("photos") or []), key=lambda p: p.get("order", 0))
    saved = []
    try:
        from PIL import Image
    except ImportError:
        Image = None
    pdir = os.path.join(PHOTOS, str(pid))
    if not dry:
        # fetch the whole gallery, then keep a mix of outdoor and (at least 4) indoor photos
        got = []
        for p in photos[:60] if Image else photos[:max_photos]:
            if not p.get("url", "").startswith("https://"):
                continue
            try:
                raw = get(p["url"], binary=True)
                if raw and Image:
                    im = Image.open(io.BytesIO(raw)).convert("RGB")
                    im.thumbnail((900, 900))
                    got.append(im)
                elif raw:
                    got.append(raw)
            except Exception:
                continue
        keep = choose([outdoor_score(im) for im in got], max_photos) if Image else range(len(got))
        for n, k in enumerate(keep, 1):
            os.makedirs(pdir, exist_ok=True)
            rel = "photos/%s/%d.jpg" % (pid, n)
            if Image:
                got[k].save(os.path.join(ROOT, rel), "JPEG", quality=72, optimize=True)
            else:
                open(os.path.join(ROOT, rel), "wb").write(got[k])
            saved.append(rel)
    det = {"id": int(pid), "title": d.get("title"), "description": text(d.get("description"))[:4000],
           "features": [text(f) for f in (d.get("features") or [])][:25],
           "agent": (d.get("agent") or {}).get("name") if isinstance(d.get("agent"), dict) else d.get("agentName"),
           "photos": saved, "photoCount": len(photos), "saved": today()}
    if not dry:
        json.dump(det, open(os.path.join(DETAILS, "%s.json" % pid), "w"), ensure_ascii=False, indent=1)
    return det


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=8)
    ap.add_argument("--max-details", type=int, default=40)
    ap.add_argument("--photos", type=int, default=8)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    homes = json.load(open(HOMES))
    by_id = {str(h["id"]): h for h in homes}
    try:
        ug = {k: v.get("group") for k, v in json.load(open(USER)).get("schools", {}).items() if v.get("group")}
    except Exception:
        ug = {}
    rep = {"date": today(), "new": [], "needsLocation": [], "statusChanges": [], "priceChanges": [], "detailsSaved": 0, "errors": []}

    search = search_all()
    rep["searchCount"] = len(search)
    cutoff = (dt.date.today() - dt.timedelta(days=a.days)).isoformat()

    # 1. new homes
    for pid, s in search.items():
        if pid in by_id:
            continue
        price, beds = s.get("price") or 0, s.get("bedrooms") or 0
        if not (1500 <= price <= 5000 and beds >= 2) or str(s.get("listedAt", ""))[:10] < cutoff:
            continue
        try:
            d = detail(pid)
        except Exception as e:
            rep["errors"].append("detail %s: %s" % (pid, e)); continue
        if not d:
            continue
        body = " ".join([text(d.get("description")), text(d.get("places_description")), " ".join(d.get("features") or [])])
        parking = s.get("parking") or 0
        if not parking:
            if PARK_NO.search(body) or not PARK_YES.search(body):
                continue
            parking = "Yes"
        co = d.get("coordinates") or {}
        lat, lng = co.get("latitude"), co.get("longitude")
        h = {"id": int(pid), "name": (d.get("title") or s.get("title") or "Home")[:60], "type": (s.get("listingPropertyType") or s.get("propertyType") or "").title(),
             "beds": beds, "parking": parking, "rent": price, "listed": str(s.get("listedAt", ""))[:10], "added": today(),
             "note": "", "status": "available"}
        if lat and lng and float(lat) != 0:
            h.update(lat=round(float(lat), 5), lng=round(float(lng), 5), mapped=True)
        else:
            pc = postcode_centre((d.get("address") or {}).get("postcode") or s.get("postcode"))
            if pc:
                h.update(lat=pc[0], lng=pc[1], approx=True, mapped=True)
            else:
                h.update(lat=None, lng=None, mapped=False, noAddress=True)
                rep["needsLocation"].append(int(pid))
        if h.get("lat") is not None:
            sch = catchment(h["lat"], h["lng"])
            h["school"] = NICE.get(sch, sch) if sch else "Unknown"
            h["cat"] = group(sch or "", ug)
        else:
            h["school"], h["cat"] = "Unknown", "Check"
        st, since = last_status(d)
        if st not in ("published", "available"):
            h["status"] = "under offer" if "offer" in st else "let / gone"
            h["statusNote"] = ("Under offer since " if "offer" in st else "Let agreed ") + since
            set_off_market(h, since)
        h["priceHistory"] = clean_history(d, price)
        h["firstAsk"] = h["priceHistory"][0][1] if h["priceHistory"] else price
        try:
            save_details(pid, d, a.photos, a.dry_run); h["saved"] = today(); rep["detailsSaved"] += 1
        except Exception as e:
            rep["errors"].append("save %s: %s" % (pid, e))
        homes.append(h); by_id[pid] = h
        rep["new"].append({"id": h["id"], "name": h["name"], "rent": price, "beds": beds, "school": h["school"], "cat": h["cat"],
                           "parking": parking, "status": h["status"], "approx": h.get("approx", False), "noAddress": h.get("noAddress", False),
                           "description": body[:1200]})

    # 2. status and price for homes already tracked
    for pid, h in by_id.items():
        if h.get("added") == today():
            continue
        s = search.get(pid)
        if s and s.get("price") and s["price"] != h.get("rent") and h.get("status") == "available":
            hist = h.get("priceHistory") or [[h.get("listed"), h.get("rent")]]
            hist.append([today(), s["price"]])
            rep["priceChanges"].append({"id": h["id"], "name": h["name"], "from": h.get("rent"), "to": s["price"]})
            h["rent"], h["priceHistory"] = s["price"], hist
            h.setdefault("firstAsk", hist[0][1])
        if h.get("status") in ("available", "off the market?") and (not s or s.get("underOfferDate")):
            try:
                d = detail(pid)
            except Exception as e:
                rep["errors"].append("detail %s: %s" % (pid, e)); continue
            old = h.get("status")
            since = ""
            if not d:
                h["status"], h["statusNote"] = "let / gone", "Removed from Places around " + today()
            else:
                st, since = last_status(d)
                if "offer" in st:
                    h["status"], h["statusNote"] = "under offer", "Under offer since " + since
                elif st not in ("published", "available"):
                    h["status"], h["statusNote"] = "let / gone", "Let agreed " + since if since else "No longer available (" + st + ")"
                elif not s and old != "off the market?":  # keep the date it was first noticed
                    h["status"], h["statusNote"] = "off the market?", "Dropped out of the Places search around " + today() + "; check"
                if d and not h.get("saved"):
                    try:
                        save_details(pid, d, a.photos, a.dry_run); h["saved"] = today(); rep["detailsSaved"] += 1
                    except Exception as e:
                        rep["errors"].append("save %s: %s" % (pid, e))
            if h.get("status") != old:
                if h["status"] != "available":
                    set_off_market(h, since if h["status"] != "off the market?" else "")
                rep["statusChanges"].append({"id": h["id"], "name": h["name"], "from": old, "to": h["status"], "note": h.get("statusNote")})
        elif h.get("status") in ("under offer", "off the market?") and s and not s.get("underOfferDate"):
            rep["statusChanges"].append({"id": h["id"], "name": h["name"], "from": h["status"], "to": "available"})
            h["status"] = "available"
            for k in ("statusNote", "statusDate", "daysOnMarket"):
                h.pop(k, None)

    # 3. backfill descriptions and photos for homes not yet saved (oldest first, capped)
    todo = [h for h in homes if not h.get("saved")]
    todo.sort(key=lambda h: (h.get("status") == "available", h.get("listed") or ""))  # gone/under offer first: most at risk
    for h in todo[:a.max_details]:
        try:
            d = detail(h["id"])
            if not d:
                h["saved"] = "unavailable"; continue
            save_details(h["id"], d, a.photos, a.dry_run); h["saved"] = today(); rep["detailsSaved"] += 1
            time.sleep(0.5)
        except Exception as e:
            rep["errors"].append("save %s: %s" % (h["id"], e))
    rep["stillToSave"] = sum(1 for h in homes if not h.get("saved"))

    if not a.dry_run:
        json.dump(homes, open(HOMES, "w"), ensure_ascii=False, indent=0)
    json.dump(rep, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
