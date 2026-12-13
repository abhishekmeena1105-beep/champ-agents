"""Headline Hawk: funding & business news scout. Reads Indian startup news RSS feeds and
extracts companies with fresh money or momentum plus the decision maker to pitch."""
import json, os, re, time, xml.etree.ElementTree as ET
from datetime import date
from html import unescape
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import ROOT, DATA, Store, fetch, llm_json, linkedin_search

FIELDS = ["found_on", "source", "company", "trigger", "amount", "round", "investors", "decision_maker",
          "title", "city", "sector", "pitch_angle", "headline", "link", "published", "linkedin_search"]

PROMPT = """You scan Indian business news for a B2B sales team that sells media features, PR and growth
services to Indian business owners: startups AND established mid-size businesses (Rs 50-1000 Cr, family
businesses, manufacturers, brands, SMEs). From the articles below, keep only ones about a specific Indian
company with a trigger: business award won, funding, acquisition, expansion/new plant/new city, launch,
big hire, IPO plans, big order, featured as an entrepreneur. Skip policy, stock markets, opinion,
politicians, government bodies and foreign-only news.
Use ONLY facts written in the text. Never guess a person; leave "" if the founder/CEO is not named.
Return JSON only: {"items":[{"article":<number>,"company":"","trigger":"funding|acquisition|expansion|launch|hire|ipo|award|order",
"amount":"","round":"","investors":"","decision_maker":"","title":"","city":"","sector":"","pitch_angle":"one line on why to pitch now"}]}

Articles:
"""


def articles(url):
    root = ET.fromstring(fetch(url))
    for it in root.iter("item"):
        desc = re.sub(r"<[^>]+>", " ", unescape(it.findtext("description", "") or ""))
        yield {"title": unescape(it.findtext("title", "") or "").strip(), "link": (it.findtext("link", "") or "").strip(),
               "published": (it.findtext("pubDate", "") or "")[:16], "description": " ".join(desc.split())[:500]}


def main():
    store = Store("headline_hawk", FIELDS, ["company", "trigger", "link"])
    seen_file = DATA / "hawk_seen_links.json"  # articles already read by the AI: never re-read
    seen = set(json.loads(seen_file.read_text())) if seen_file.exists() else set()
    unread = 0
    stop_at = time.time() + 60 * float(os.environ.get("HAWK_MINUTES", "25"))
    for line in (ROOT / "config" / os.environ.get("FEEDS_FILE", "feeds.txt")).read_text(encoding="utf-8").splitlines():
        if "|" not in line or line.lstrip().startswith("#"):
            continue
        source, url = [x.strip() for x in line.split("|", 1)]
        try:
            arts = [a for a in articles(url) if a["link"] not in seen]
            unread += len(arts)
        except Exception as ex:
            print(f"{source}: feed failed ({ex})"); continue
        n = 0
        for start in range(0, len(arts), 12):
            if time.time() > stop_at:
                print("  time budget used; the rest continues next run"); break
            batch = arts[start:start + 12]
            text = "\n".join(f"[{i}] {a['title']}\n{a['description']}" for i, a in enumerate(batch))
            for x in llm_json(PROMPT + text).get("items", []):
                i = x.get("article")
                if not isinstance(i, int) or not 0 <= i < len(batch) or not x.get("company"):
                    continue
                a = batch[i]
                n += store.add({"found_on": str(date.today()), "source": source, **{k: x.get(k, "") for k in
                                ["company", "trigger", "amount", "round", "investors", "decision_maker", "title", "city", "sector", "pitch_angle"]},
                                "headline": a["title"], "link": a["link"], "published": a["published"],
                                "linkedin_search": linkedin_search(x.get("decision_maker") or "founder", x["company"])})
            seen.update(a["link"] for a in batch)
            time.sleep(16)
        print(f"{source}: {len(arts)} articles, {n} new leads")
    store.save()
    if os.environ.get("FEEDS_FILE") == "backfill_feeds.txt" and time.time() <= stop_at and unread == 0:
        (DATA / "backfill_done").write_text("all older news read")
        print("Older news: everything read. Backfill switches itself off.")
    seen_file.write_text(json.dumps(sorted(seen)))


if __name__ == "__main__":
    main()
