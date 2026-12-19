"""List public-domain images in Commons categories. Prints JSON."""
import json, sys, time, requests
UA = {"User-Agent": "SentinelCRT/1.0 (+https://github.com/e2equiel/sentinel-crt)"}
API = "https://commons.wikimedia.org/w/api.php"
def get(params):
    for i in range(5):
        r = requests.get(API, params={"format": "json", "action": "query", **params}, headers=UA, timeout=30)
        j = r.json()
        if "error" not in j:
            return j
        time.sleep(3 * (i + 1))
    raise RuntimeError(j["error"])
def members(cat, n=60, depth=1):
    j = get({"list": "categorymembers", "cmtitle": cat, "cmtype": "file|subcat", "cmlimit": 200})
    files = [m["title"] for m in j["query"]["categorymembers"] if m["ns"] == 6][:n]
    if depth > 0:
        for sub in [m["title"] for m in j["query"]["categorymembers"] if m["ns"] == 14][:12]:
            if len(files) >= n:
                break
            files += members(sub, n - len(files), depth - 1)
    return files
def info(ts):
    j = get({"titles": "|".join(ts), "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 1000})
    out = []
    for pg in j["query"]["pages"].values():
        ii = (pg.get("imageinfo") or [{}])[0]; md = ii.get("extmetadata", {})
        lic = (md.get("LicenseShortName", {}) or {}).get("value", "")
        if not lic.lower().startswith("public domain") and lic.upper() not in ("PD", "CC0"):
            continue
        thumb = str(ii.get("thumburl", "")).split("?")[0]
        if not thumb.lower().endswith((".jpg", ".jpeg", ".png")):
            continue
        out.append({"title": pg["title"], "thumb": thumb, "page": ii.get("descriptionurl"), "license": lic})
    return out
res, seen = [], set()
for cat in sys.argv[1:]:
    try:
        ts = [t for t in members(cat) if t not in seen]
    except Exception as e:
        print(cat, e, file=sys.stderr); continue
    seen.update(ts)
    for i in range(0, len(ts), 50):
        got = info(ts[i:i + 50]); res += got
    print(cat, len(ts), file=sys.stderr)
    time.sleep(1)
json.dump(res, sys.stdout, indent=1)
