#!/usr/bin/env python3
"""Weekly update for the Jersey homes app.

Reads Places.je (rentals and sales), adds new homes to data/homes.json, keeps each home's
asking-price history and status (under offer / let), and saves a copy of each
home's description (data/details/<id>.json) and up to 8 photos (at least 4 indoor where the advert has them) (photos/<id>/N.jpg),
so the record survives after the advert is taken down.
It also keeps data/forsale.json: family houses for sale in the Preferred and Check catchments
that have been hard to sell (3+ months on the market, cut 5%+, or empty), whose owners might agree to let.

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
    """Every Places listing, split into rentals and sales. Places now ignores the listingType filter and
    returns rentals and sales mixed, so read every page (about 96 in Dec 2026) rather than a fixed number."""
    rent, sale, page = {}, {}, 1
    while page <= 250:
        r = get("https://places.je/api/search/properties?listingType=rent&page=%d" % page) or {}
        rows = r.get("data") or []
        if not rows:
            break
        for x in rows:
            (sale if x.get("listingType") == "FOR_SALE" else rent)[str(x.get("id"))] = x
        if not (r.get("meta") or {}).get("has_next_page", True):
            break
        page += 1
        time.sleep(0.3)
    return rent, sale


_cache = {}


def detail(pid):
    if str(pid) in _cache:
        return _cache[str(pid)]
    r = get("https://places.je/api/v1/properties/%s" % pid)
    _cache[str(pid)] = r and r.get("data", r)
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


# ---- several adverts for one home (different agents, or a re-listing): Places links them by master_property_id
MANUAL_LINKS = {68512: 68531}  # same flat, two agents, not linked by Places (The Fulmar, Apartment 2)


def agency(d):
    a = d.get("agency")
    return a.get("name") if isinstance(a, dict) else None


def link_info(h, d, by_id):
    """Set agent, master (shared by every advert of the same home) and forSale from a Places detail record.
    Returns the untracked rental adverts of the same home."""
    if agency(d):
        h["agent"] = agency(d)
    m = d.get("master_property_id")
    if h["id"] in MANUAL_LINKS:
        other = by_id.get(str(MANUAL_LINKS[h["id"]]))
        m = (other or {}).get("master") or m
        h["linkNote"] = "Same home as %s (matched by hand: Places doesn't link them)" % MANUAL_LINKS[h["id"]]
    if m:
        h["master"] = int(m)
    sale, rent = [], []
    for x in d.get("sibling_listings") or []:
        if x.get("listingType") == "FOR_SALE" and x.get("publicationStatus", "PUBLISHED") == "PUBLISHED":
            sale.append({"id": int(x["id"]), "price": x.get("price"), "agent": x.get("agentName")})
        elif x.get("listingType") == "FOR_RENT" and str(x.get("id")) not in by_id:
            rent.append(str(x["id"]))
    if sale:
        h["forSale"] = sale
    else:
        h.pop("forSale", None)
    return rent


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


# ---- houses for sale that have been hard to sell: owners may agree to let them (data/forsale.json)
FORSALE = os.path.join(ROOT, "data", "forsale.json")
SALE_MIN, SALE_MAX = 450000, 1200000   # roughly £1,700-£4,500 a month at 4-5% of the price a year
SALE_BEDS = (3, 5)
SALE_STALE_DAYS, SALE_CUT = 90, 5      # on the market 3+ months, or cut by 5%+, or empty
MANUAL_SALE = {68665}                  # Richmond, La Route de la Haule: picked by hand (no garden, rented parking)
EMPTY = re.compile(r"\bvacant\b|no onward chain|chain[- ]free|no chain|immediate possession|\bempty\b", re.I)
GARDEN = re.compile(r"garden|grounds|lawn", re.I)
FTB = re.compile(r"first[- ]time buyer|share transfer", re.I)


def sale_name(s):
    """The advert's title, unless it's a sales line ("Detached 3 bedroom ...") rather than a name."""
    t, a = (s.get("title") or "").strip(), (s.get("addressLine1") or "").strip()
    if a and (not t or len(t) > 45 or re.search(r"\bbed(room)?s?\b", t, re.I)):
        t = a + (", " + s["addressLine2"] if s.get("addressLine2") and len(a) < 25 else "")
    return (t or "House")[:60]


def sale_flags(d):
    body = " ".join([text(d.get("description")), " ".join(text(f) for f in (d.get("features") or []))])
    return {"empty": bool(EMPTY.search(body)), "garden": bool(GARDEN.search(body)),
            "parking": bool(PARK_YES.search(body)) and not PARK_NO.search(body), "ftb": bool(FTB.search(body)),
            "sqft": d.get("floor_area_sqft"), "parish": (d.get("address") or {}).get("parish"),
            "hist": [[p.get("from_date"), p.get("price")] for p in (d.get("price_history") or []) if p.get("price")],
            "sibs": [{"id": int(x["id"]), "agent": x.get("agentName"), "price": x.get("price")} for x in (d.get("sibling_listings") or [])
                     if x.get("listingType") == "FOR_SALE" and x.get("publicationStatus", "PUBLISHED") == "PUBLISHED"]}


def update_forsale(sales, homes, ug, rep, dry):
    try:
        old = json.load(open(FORSALE))
    except Exception:
        old = {}
    seen = old.get("checked", {})          # per advert: catchment and advert flags, so they aren't fetched every week
    prev = {str(h["id"]): h for h in old.get("homes", [])}
    rented = {str(x["id"]) for h in homes for x in (h.get("forSale") or [])} | {str(h.get("master")) for h in homes if h.get("master")}
    day = dt.date.today()
    picked = {}
    manual_m = {str(sales[str(i)].get("masterPropertyId")) for i in MANUAL_SALE if str(i) in sales and sales[str(i)].get("masterPropertyId")}
    for pid, s in sales.items():
        manual = int(pid) in MANUAL_SALE or str(s.get("masterPropertyId")) in manual_m
        price, beds = s.get("price") or 0, s.get("bedrooms") or 0
        if not manual and (s.get("isCommercial") or s.get("propertyType") not in ("HOUSE", "BUNGALOW")
                           or not SALE_BEDS[0] <= beds <= SALE_BEDS[1] or not SALE_MIN <= price <= SALE_MAX):
            continue
        lat, lng = s.get("latitude"), s.get("longitude")
        if not lat or not lng:
            continue
        if pid in rented or str(s.get("masterPropertyId")) in rented:
            continue  # its owners already advertise it to rent: it's on the map as a rental
        c = seen.get(pid) or {}
        if "school" not in c:
            try:
                sch = catchment(lat, lng)
            except Exception as e:
                rep["errors"].append("sale catchment %s: %s" % (pid, e)); continue
            c["raw"], c["school"] = sch, (NICE.get(sch, sch) if sch else None)
            seen[pid] = c
            time.sleep(0.1)
        cat = group(c.get("raw") or "", ug) if c.get("raw") else None
        if not manual and cat not in ("Preferred", "Check"):
            continue
        if "sibs" not in c:
            try:
                d = detail(pid)
            except Exception as e:
                rep["errors"].append("sale detail %s: %s" % (pid, e)); continue
            if not d:
                continue
            c.update(sale_flags(d)); seen[pid] = c
            time.sleep(0.15)
        title = s.get("title") or ""
        if not manual and (c.get("ftb") or not (c.get("garden") and c.get("parking")) or re.search(r"\b(apartment|flat|maisonette)\b", title, re.I)):
            continue
        listed = str(s.get("originallyListedAt") or s.get("listedAt") or "")[:10]
        p0 = prev.get(pid) or {}
        hist = p0.get("priceHistory") or sorted(c.get("hist") or []) or [[listed, price]]
        if hist[-1][1] != price:
            hist = hist + [[today(), price]]
            if p0:
                rep.setdefault("salePriceChanges", []).append({"id": int(pid), "name": p0.get("name"), "from": hist[-2][1], "to": price})
        top = max(p[1] for p in hist)
        cut = round(100 * (top - price) / top, 1) if top else 0
        try:
            days = (day - dt.date.fromisoformat(listed)).days
        except ValueError:
            days = 0
        if not manual and not (days >= SALE_STALE_DAYS or cut >= SALE_CUT or c.get("empty")):
            continue
        h = {"id": int(pid), "master": s.get("masterPropertyId"), "name": sale_name(s),
             "parish": c.get("parish"), "type": (s.get("propertyType") or "").title(), "beds": beds, "price": price, "top": top,
             "priceHistory": hist, "listed": listed, "school": c["school"], "cat": cat, "lat": round(float(lat), 5), "lng": round(float(lng), 5),
             "agent": s.get("agentName"), "empty": c.get("empty"), "garden": c.get("garden"), "parking": c.get("parking"),
             "sqft": c.get("sqft"), "img": s.get("imageUrl"), "added": p0.get("added") or today()}
        if manual:
            h["pick"] = True
        k = str(h["master"] or pid)
        if k in picked:  # same house with several agents: keep the longest-running advert, list the others
            a, b = picked[k], h
            first, other = (a, b) if a["listed"] <= b["listed"] else (b, a)
            first.setdefault("others", []).append({"id": other["id"], "agent": other["agent"], "price": other["price"]})
            first["others"] += other.get("others", [])
            first["pick"] = a.get("pick") or b.get("pick")
            picked[k] = first
        else:
            picked[k] = h
    out = sorted(picked.values(), key=lambda h: h["listed"])
    for h in out:  # other agents advertising the same house (Places' search shows only one advert per house)
        o = [x for x in (seen.get(str(h["id"])) or {}).get("sibs") or [] if x["id"] != h["id"]]
        if o:
            h["others"] = o
        else:
            h.pop("others", None)
    now = {str(h["id"]) for h in out}
    rep["saleNew"] = [{"id": h["id"], "name": h["name"], "price": h["price"], "school": h["school"]} for h in out if str(h["id"]) not in prev]
    rep["saleGone"] = [{"id": int(k), "name": v.get("name")} for k, v in prev.items() if k not in now]
    rep["saleCount"] = len(out)
    if not dry:
        json.dump({"updated": today(), "homes": out, "checked": seen}, open(FORSALE, "w"), ensure_ascii=False, indent=0)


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
    rep = {"date": today(), "new": [], "extraAdverts": [], "needsLocation": [], "statusChanges": [], "priceChanges": [], "detailsSaved": 0, "errors": []}

    search, sales = search_all()
    rep["searchCount"] = len(search)
    rep["saleSearchCount"] = len(sales)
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
        link_info(h, d, by_id)
        homes.append(h); by_id[pid] = h
        twin = next((o for o in homes if o is not h and h.get("master") and o.get("master") == h["master"]), None)
        if twin:
            rep["extraAdverts"].append({"id": h["id"], "agent": h.get("agent"), "rent": price, "status": h["status"], "sameHomeAs": twin["id"], "name": twin["name"]})
            continue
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

    # 2b. link adverts of the same home, and add rental adverts of tracked homes that aren't tracked yet
    for h in list(homes):
        if h.get("status") not in ("available", "off the market?") and h.get("master"):
            continue  # gone homes: keep what we have
        try:
            d = detail(h["id"])
        except Exception as e:
            rep["errors"].append("detail %s: %s" % (h["id"], e)); continue
        if not d:
            continue
        for sid in link_info(h, d, by_id):
            try:
                sd = detail(sid)
            except Exception as e:
                rep["errors"].append("detail %s: %s" % (sid, e)); continue
            if not sd or sd.get("transaction_type") not in (None, "rent"):
                continue
            n = {k: h.get(k) for k in ("type", "beds", "parking", "lat", "lng", "mapped", "approx", "est", "estNote", "school", "cat", "note") if h.get(k) is not None}
            n.update(id=int(sid), name=h["name"], rent=sd.get("price") or h["rent"], listed=str(sd.get("listedAt") or sd.get("created_at") or "")[:10],
                     added=today(), status="available")
            st, since = last_status(sd)
            if sd.get("status") in ("under_offer",) or "offer" in st:
                n["status"], n["statusNote"] = "under offer", "Under offer since " + (since or "?")
                set_off_market(n, since)
            elif st not in ("published", "available"):
                n["status"], n["statusNote"] = "let / gone", "No longer available (" + st + ")"
                set_off_market(n, since)
            n["priceHistory"] = clean_history(sd, n["rent"]); n["firstAsk"] = n["priceHistory"][0][1] if n["priceHistory"] else n["rent"]
            link_info(n, sd, by_id)
            n["master"] = h.get("master") or n.get("master")
            try:
                save_details(sid, sd, a.photos, a.dry_run); n["saved"] = today(); rep["detailsSaved"] += 1
            except Exception as e:
                rep["errors"].append("save %s: %s" % (sid, e))
            homes.append(n); by_id[sid] = n
            rep["extraAdverts"].append({"id": n["id"], "agent": n.get("agent"), "rent": n["rent"], "status": n["status"], "sameHomeAs": h["id"], "name": h["name"]})

    for k, v in MANUAL_LINKS.items():
        if str(k) in by_id and str(v) in by_id and by_id[str(v)].get("master"):
            by_id[str(k)]["master"] = by_id[str(v)]["master"]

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

    # 4. houses for sale that might be let instead
    update_forsale(sales, homes, ug, rep, a.dry_run)

    if not a.dry_run:
        json.dump(homes, open(HOMES, "w"), ensure_ascii=False, indent=0)
    json.dump(rep, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
