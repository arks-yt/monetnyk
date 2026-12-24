"""Download freely licensed Ukrainian circulation coin images from Wikimedia Commons,
crop each coin and label it by nominal. Writes data/ with sources.csv and contact sheets."""
import csv, io, os, re, time, hashlib, shutil
import cv2, numpy as np, requests

API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "monetnyk-coin-trainer/0.1 (https://github.com/arks-yt/monetnyk)"}
ROOTS = ["Category:Coins of the Ukrainian hryvnia", "Category:Coins of Ukraine"]
OUT = "data"
SKIP = re.compile(r"gold|silver|bullion|commemorat|souvenir|banknote|блістер|пам.ят|золот|срібн|logo|map", re.I)
FREE = re.compile(r"public domain|^pd|cc0|cc[ -]by", re.I)

def nominal(text):
    t = text.lower().replace("_", " ")
    for n in ("50", "25", "10", "5", "2", "1"):
        if re.search(rf"(?<![\d.,]){n}[ -]?(kop|коп)", t): return n + "k"
    for n in ("10", "5", "2", "1"):
        if re.search(rf"(?<![\d.,]){n}[ -]?(hryv|griv|uah|грн|грив)", t): return n + "h"
    return None

session = requests.Session(); session.headers.update(UA)

def get(url, **params):
    for attempt in range(6):
        r = session.get(url, params=params or None, timeout=60)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(min(int(r.headers.get("retry-after", 0) or 0) or 10 * (attempt + 1), 60)); continue
        r.raise_for_status(); return r
    raise RuntimeError("gave up: " + url)

def api(**p):
    p.update(format="json", action="query")
    cont = {}
    while True:
        j = get(API, **p, **cont).json(); time.sleep(0.5)
        yield j.get("query", {})
        if "continue" not in j: return
        cont = j["continue"]

def walk():
    """file title -> names of the categories it was reached through"""
    seen, files, queue = set(), {}, [(c, c, 0) for c in ROOTS]
    while queue:
        cat, path, depth = queue.pop(0)
        if cat in seen: continue
        seen.add(cat)
        for q in api(list="categorymembers", cmtitle=cat, cmlimit="500", cmtype="file|subcat"):
            for m in q.get("categorymembers", []):
                if m["ns"] == 14 and depth < 4 and not SKIP.search(m["title"]):
                    queue.append((m["title"], path + " " + m["title"], depth + 1))
                elif m["ns"] == 6:
                    files.setdefault(m["title"], path)
    return files

def crops(img):
    h, w = img.shape[:2]
    k = 900 / max(h, w)
    if k < 1: img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    g = cv2.medianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 5)
    c = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT, dp=1.5, minDist=min(h, w) * 0.6, param1=100, param2=50,
                         minRadius=int(min(h, w) * 0.25), maxRadius=int(max(h, w) * 0.55))
    if c is None: return []
    out = []
    for x, y, r in c[0][:4]:
        x, y, r = int(x), int(y), int(r * 1.04)
        if x - r < -r * 0.1 or y - r < -r * 0.1 or x + r > w + r * 0.1 or y + r > h + r * 0.1: continue
        pad = cv2.copyMakeBorder(img, r, r, r, r, cv2.BORDER_REPLICATE)
        out.append(cv2.resize(pad[y:y + 2 * r, x:x + 2 * r], (256, 256), interpolation=cv2.INTER_AREA))
    return out

def sheet(paths, dest):
    cols = 8
    canvas = np.full(((len(paths) + cols - 1) // cols * 180, cols * 160, 3), 255, np.uint8)
    for i, p in enumerate(paths):
        y, x = i // cols * 180, i % cols * 160
        canvas[y:y + 160, x:x + 160] = cv2.resize(cv2.imread(p), (160, 160))
        cv2.putText(canvas, os.path.basename(p)[:-4], (x + 4, y + 175), 0, 0.45, (0, 0, 0), 1)
    cv2.imwrite(dest, canvas)

def main():
    shutil.rmtree(OUT, ignore_errors=True); os.makedirs(OUT + "/sheets")
    files = walk()
    wanted = {}
    for title, path in files.items():
        if SKIP.search(title): continue
        n = nominal(title) or nominal(path)
        if n and re.search(r"\.(jpe?g|png|webp|gif)$", title, re.I): wanted[title] = n
    print(len(files), "files found,", len(wanted), "with a circulation nominal")
    rows, saved, titles = [], {}, sorted(wanted)
    for i in range(0, len(titles), 40):
        for q in api(prop="imageinfo", titles="|".join(titles[i:i + 40]), iiprop="url|extmetadata", iiurlwidth="960"):
            for page in q.get("pages", {}).values():
                info = (page.get("imageinfo") or [None])[0]
                if not info: continue
                meta = info.get("extmetadata", {})
                val = lambda key: re.sub("<[^>]+>", "", str(meta.get(key, {}).get("value", ""))).strip()
                title, lic = page["title"], val("LicenseShortName")
                if not FREE.search(lic): continue
                try:
                    raw = get(info.get("thumburl") or info["url"]).content; time.sleep(1)
                    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
                    found = crops(img) if img is not None else []
                except Exception as e:
                    print("skip", title, e); continue
                n = wanted[title]; os.makedirs(f"{OUT}/{n}", exist_ok=True)
                for j, c in enumerate(found):
                    name = f"{n}-{hashlib.md5(title.encode()).hexdigest()[:6]}-{j}.jpg"
                    cv2.imwrite(f"{OUT}/{n}/{name}", c, [cv2.IMWRITE_JPEG_QUALITY, 92])
                    saved.setdefault(n, []).append(f"{OUT}/{n}/{name}")
                    rows.append([name, n, title, lic, val("Artist"), info.get("descriptionurl", "")])
    with open(OUT + "/sources.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["file", "nominal", "title", "license", "author", "page"]); w.writerows(rows)
    for n, p in saved.items(): sheet(sorted(p), f"{OUT}/sheets/{n}.jpg")
    print({n: len(p) for n, p in sorted(saved.items())})

if __name__ == "__main__":
    main()
