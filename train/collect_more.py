"""Second pass: full-text search on Wikimedia Commons plus Openverse. Only CC0, public domain,
CC BY and CC BY-SA. Writes data2/ with candidates to be checked by hand."""
import csv, hashlib, os, re, shutil, time
import cv2, numpy as np
from collect import api, crops, get, nominal, FREE

OUT = "data2"
BAD = re.compile(r"banknote|купюр|банкнот|stamp|map|logo|NC|ND", re.I)
BADLIC = re.compile(r"\bNC\b|\bND\b|-nc|-nd", re.I)
QUERIES = ["Ukraine coin", "Ukrainian coin", "Ukraine coins kopiyok", "hryvnia coin", "hryvni coin", "hryven coin",
           "kopiyka", "kopiyky", "kopiyok", "монета України", "копійок", "копійка", "гривня монета", "гривні монета",
           "гривень монета", "монета Украины копеек украина"]
NOTE = re.compile(r"banknote|купюр|банкнот|postage|map of", re.I)

def commons():
    seen = {r["title"] for r in csv.DictReader(open("data/sources.csv", encoding="utf-8"))}
    titles = set()
    for q in QUERIES:
        n = 0
        for res in api(list="search", srsearch=q, srnamespace="6", srlimit="500"):
            for m in res.get("search", []):
                titles.add(m["title"]); n += 1
            if n >= 1500: break
    titles = sorted(t for t in titles - seen
                    if re.search(r"\.(jpe?g|png|webp|gif|tiff?)$", t, re.I) and not NOTE.search(t))
    print("commons candidates", len(titles))
    for i in range(0, len(titles), 40):
        for res in api(prop="imageinfo", titles="|".join(titles[i:i + 40]), iiprop="url|extmetadata", iiurlwidth="960"):
            for page in res.get("pages", {}).values():
                info = (page.get("imageinfo") or [None])[0]
                if not info: continue
                meta = info.get("extmetadata", {})
                val = lambda k: re.sub("<[^>]+>", "", str(meta.get(k, {}).get("value", ""))).strip()
                lic = val("LicenseShortName")
                text = " ".join([page["title"], val("ImageDescription"), val("Categories")])
                if not FREE.search(lic) or BADLIC.search(lic): continue
                if not re.search(r"ukrain|україн|украин|hryv|грив|kopiy|копійк|копійо", text, re.I): continue
                yield info.get("thumburl") or info["url"], page["title"], lic, val("Artist"), info.get("descriptionurl", "")

def openverse():
    for q in QUERIES:
        for page in range(1, 6):
            try:
                j = get("https://api.openverse.org/v1/images/", q=q, license="cc0,pdm,by,by-sa", page=page, page_size=20).json()
            except Exception as e:
                print("openverse stop", q, page, e); break
            time.sleep(4)
            for r in j.get("results", []):
                if r.get("source") == "wikimedia" or NOTE.search(r.get("title") or ""): continue
                text = (r.get("title") or "") + " " + " ".join(t.get("name", "") for t in r.get("tags") or [])
                if re.search(r"coin|монет|kopi|hryv|грив|копі", text, re.I) and re.search(r"ukrain|україн|украин|hryv|kopiy|грив|копі", text, re.I):
                    yield r["url"], r.get("title") or r["id"], r["license"], r.get("creator") or "", r.get("foreign_landing_url") or ""
            if page >= j.get("page_count", 0): break

def main():
    shutil.rmtree(OUT, ignore_errors=True); os.makedirs(OUT + "/crops"); os.makedirs(OUT + "/sheets")
    rows, done, hashes = [], set(), []
    start = time.time()
    log = open(OUT + "/sources.csv", "w", newline="", encoding="utf-8"); writer = csv.writer(log)
    writer.writerow(["file", "guess", "title", "license", "author", "page"])
    for source in (commons,):   # Openverse gave street photos and rate limits, so it is not used
        try:
            for url, title, lic, author, link in source():
                if time.time() - start > 3000: break
                if url in done: continue
                done.add(url)
                try:
                    raw = get(url).content; time.sleep(0.7)
                    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
                    found = crops(img) if img is not None else []
                except Exception as e:
                    print("skip", title, e); continue
                for k, c in enumerate(found):
                    g = cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY), (9, 8)); h = (g[:, 1:] > g[:, :-1]).flatten()
                    if any(int((h != o).sum()) <= 2 for o in hashes): continue   # near duplicate
                    hashes.append(h)
                    name = f"{len(rows):05d}"
                    cv2.imwrite(f"{OUT}/crops/{name}.jpg", c, [cv2.IMWRITE_JPEG_QUALITY, 92])
                    rows.append([name, nominal(title) or "", title, lic, author, link]); writer.writerow(rows[-1]); log.flush()
                if len(rows) >= 2500: break
        except Exception as e:
            print("source failed", source.__name__, e)
        print(source.__name__, "done, crops so far", len(rows), flush=True)
    for s in range(0, len(rows), 100):
        canvas = np.full((10 * 145, 10 * 128, 3), 255, np.uint8)
        for i, r in enumerate(rows[s:s + 100]):
            y, x = i // 10 * 145, i % 10 * 128
            canvas[y:y + 128, x:x + 128] = cv2.resize(cv2.imread(f"{OUT}/crops/{r[0]}.jpg"), (128, 128))
            cv2.putText(canvas, r[0], (x + 30, y + 141), 0, 0.45, (0, 0, 0), 1)
        cv2.imwrite(f"{OUT}/sheets/{s // 100:02d}.jpg", canvas)
    print("total", len(rows))

if __name__ == "__main__":
    main()
