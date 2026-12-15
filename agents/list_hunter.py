"""List Hunter: reads public lists (Forbes India 30 Under 30, award winners, D2C brand lists, VC
portfolio pages) and pulls out Indian business people and companies. A source line can be a URL or
'search: <query>' (free web search, top results read). Each page is read once."""
import hashlib, html, json, os, re, sys, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from datetime import date
from common import ROOT, DATA, Store, fetch, llm_json, web_search

FIELDS = ["found_on", "list_name", "person", "designation", "company", "sector", "note", "source_url"]
SEEN = DATA / "list_seen_pages.json"
PROMPT = """This text is from a public page: "{name}" ({url}). Extract every INDIAN business person and/or
Indian company listed on it (founders, CEOs, MDs, owners, award winners, portfolio companies, brands,
leading doctors who run clinics or hospitals, finance creators). Skip
foreign-only entries, investors' own staff bios, politicians and celebrities. Use ONLY what the text says;
never guess. If only a company is listed, leave person "". Return JSON only:
{{"entries":[{{"person":"","designation":"","company":"","sector":"","note":"why listed, few words"}}]}}

Text:
{text}"""


def page_text(url):
    raw = fetch(url, 40).decode("utf-8", "ignore")
    raw = re.sub(r"(?s)<script.*?</script>|<style.*?</style>|<nav.*?</nav>|<footer.*?</footer>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw))).strip()


def main():
    stop_at = time.time() + 60 * float(os.environ.get("LIST_MINUTES", "15"))
    seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()
    store = Store("list_hunter", FIELDS, ["person", "company"])
    for line in (ROOT / "config" / "lists.txt").read_text(encoding="utf-8").splitlines():
        if "|" not in line or line.lstrip().startswith("#"):
            continue
        if time.time() > stop_at:
            print("  time budget used; the rest continues next run"); break
        name, src = [x.strip() for x in line.split("|", 1)]
        urls = [r["url"] for r in web_search(src[7:].strip(), 6)][:5] if src.lower().startswith("search:") else [src]
        for url in urls:
            if url in seen or time.time() > stop_at or "youtube.com" in url:
                continue
            try:
                text = page_text(url)
            except Exception as ex:
                print(f"  {name}: could not read {url} ({ex})"); seen.add(url); continue
            n, ok = 0, True
            for s in range(0, min(len(text), 60000), 7000):
                res = llm_json(PROMPT.format(name=name, url=url, text=text[s:s + 7000]), 4000)
                if not res:
                    ok = False; break
                for e in res.get("entries", []):
                    if not isinstance(e, dict) or not (e.get("company") or e.get("person")):
                        continue
                    n += store.add({"found_on": str(date.today()), "list_name": name, "person": (e.get("person") or "").strip(),
                                    "designation": e.get("designation", ""), "company": (e.get("company") or "").strip(),
                                    "sector": e.get("sector", ""), "note": e.get("note", ""), "source_url": url})
                time.sleep(3)
            if ok:
                seen.add(url)
            print(f"{name}: {url[:80]} -> {n} new")
    store.save()
    SEEN.write_text(json.dumps(sorted(seen)))


if __name__ == "__main__":
    main()
