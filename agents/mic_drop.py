"""Mic Drop: podcast & stage scout. Reads the latest episodes of Indian founder podcasts
(public YouTube RSS, no login) and extracts business guests. People chasing reach are buyers."""
import json, time, xml.etree.ElementTree as ET
from datetime import date
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import ROOT, DATA, Store, fetch, llm_json, linkedin_search

FIELDS = ["found_on", "podcast", "guest_name", "role", "company", "sector", "why_relevant",
          "episode_title", "video_url", "published", "linkedin_search"]
NS = {"a": "http://www.w3.org/2005/Atom", "m": "http://search.yahoo.com/mrss/"}

PROMPT = """You extract podcast guests for a B2B sales team in India.
For each episode below, list the main guest(s) who are founders, CEOs, MDs, CXOs, investors or
business leaders of INDIAN businesses (Indian person or company operating in India). Skip foreigners,
politicians, actors, athletes, the host ({host}), celebrities with no business, comedians, spiritual
speakers, clips with no named guest, and solo episodes. Use ONLY names and companies written in
the title or description. Never guess. If unknown, use "".
Return JSON only: {{"guests":[{{"episode":<number>,"guest_name":"","role":"","company":"","sector":"","why_relevant":""}}]}}

Episodes:
{episodes}"""


def episodes(cid):
    for e in ET.fromstring(fetch(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}")).findall("a:entry", NS):
        d = e.find("m:group/m:description", NS)
        yield {"title": e.findtext("a:title", "", NS), "url": e.find("a:link", NS).get("href"),
               "published": e.findtext("a:published", "", NS)[:10],
               "description": ((d.text or "") if d is not None else "")[:600]}


def main():
    store = Store("mic_drop", FIELDS, ["guest_name", "video_url"])
    seen_file = DATA / "mic_seen_videos.json"  # episodes already read: never re-read
    seen = set(json.loads(seen_file.read_text())) if seen_file.exists() else set()
    for line in (ROOT / "config" / "channels.txt").read_text(encoding="utf-8").splitlines():
        if "|" not in line or line.lstrip().startswith("#"):
            continue
        podcast, cid = [x.strip() for x in line.split("|", 1)]
        try:
            eps = [e for e in episodes(cid) if e["url"] not in seen]
        except Exception as ex:
            print(f"{podcast}: feed failed ({ex})"); continue
        if not eps:
            print(f"{podcast}: no new episodes"); continue
        text = "\n".join(f"[{i}] TITLE: {e['title']}\nDESCRIPTION: {e['description']}" for i, e in enumerate(eps))
        res = llm_json(PROMPT.format(host=podcast, episodes=text))
        if res:
            seen.update(e["url"] for e in eps)
        n = 0
        for g in res.get("guests", []):
            i, name = g.get("episode"), (g.get("guest_name") or "").strip()
            if not isinstance(i, int) or not 0 <= i < len(eps) or not name or name.lower() in podcast.lower():
                continue
            e = eps[i]
            n += store.add({"found_on": str(date.today()), "podcast": podcast, "guest_name": name,
                            "role": g.get("role", ""), "company": g.get("company", ""), "sector": g.get("sector", ""),
                            "why_relevant": g.get("why_relevant", ""), "episode_title": e["title"],
                            "video_url": e["url"], "published": e["published"],
                            "linkedin_search": linkedin_search(name, g.get("company", ""))})
        print(f"{podcast}: {len(eps)} episodes, {n} new guests")
        time.sleep(16)
    store.save()
    seen_file.write_text(json.dumps(sorted(seen)))


if __name__ == "__main__":
    main()
