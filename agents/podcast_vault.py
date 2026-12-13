"""Podcast Vault: goes through the FULL history of each Indian business podcast channel (not just the
latest 15 episodes) and pulls out guest names. Titles only; public YouTube listing, no login.
Continues from where it stopped each run."""
import json, os, subprocess, sys, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from datetime import date
from common import ROOT, DATA, Store, llm_json, linkedin_search

FIELDS = ["found_on", "podcast", "guest_name", "role", "company", "sector", "episode_title", "video_url"]
SEEN = DATA / "vault_seen_videos.json"
PROMPT = """These are YouTube video titles from the Indian podcast/show "{show}". For each title that names a
guest who is an INDIAN business person (founder, CEO, MD, CXO, investor, business owner, Shark Tank
pitcher), extract them. Skip the host, foreigners, politicians, actors, athletes, comedians, spiritual
speakers and titles with no named person. Use ONLY what the title says; never guess. Unknown = "".
Return JSON only: {{"guests":[{{"i":<number>,"guest_name":"","role":"","company":"","sector":""}}]}}

Titles:
{titles}"""


def channel_videos(src):
    url = f"https://www.youtube.com/channel/{src}/videos" if src.startswith("UC") else f"https://www.youtube.com/@{src.lstrip('@')}/videos"
    out = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "--ignore-errors", "--print", "%(id)s\t%(title)s", url],
                         capture_output=True, text=True, timeout=600).stdout
    return [l.split("\t", 1) for l in out.splitlines() if "\t" in l]


FOUND = DATA / "vault_channels_found.json"
PICK = """These are YouTube channels. Keep only INDIAN podcasts or interview shows that regularly host business
guests (founders, CEOs, business owners, investors, professionals in a niche like real estate). Drop solo
creators with no guests, news channels, foreign shows, motivational speakers without guests.
Return JSON only: {{"keep":[<numbers>]}}

{chans}"""


def discover():
    """Find Indian business podcasts on YouTube (once a week). Returns {name: channel_id}."""
    found = json.loads(FOUND.read_text()) if FOUND.exists() else {"checked": 0, "channels": {}}
    if time.time() - found["checked"] < 7 * 86400:
        return found["channels"]
    cands = {}
    for q in (ROOT / "config" / "podcast_searches.txt").read_text(encoding="utf-8").splitlines():
        if not q.strip() or q.startswith("#"):
            continue
        url = "https://www.youtube.com/results?search_query=" + q.strip().replace(" ", "+") + "&sp=EgIQAg%3D%3D"
        try:
            out = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "--playlist-end", "20",
                                  "--print", "%(channel)s\t%(channel_id)s", url], capture_output=True, text=True, timeout=120).stdout
        except Exception:
            continue
        for l in out.splitlines():
            if "\t" in l:
                n, c = l.split("\t", 1)
                if c.startswith("UC"):
                    cands.setdefault(c.strip(), n.strip())
    items = list(cands.items())
    for s in range(0, len(items), 60):
        batch = items[s:s + 60]
        res = llm_json(PICK.format(chans="\n".join(f"[{i}] {n}" for i, (_, n) in enumerate(batch))), 1500)
        for i in res.get("keep", []):
            if isinstance(i, int) and 0 <= i < len(batch):
                found["channels"][batch[i][1]] = batch[i][0]
    found["checked"] = time.time()
    FOUND.write_text(json.dumps(found, ensure_ascii=False))
    print(f"Podcast Finder: {len(cands)} channels checked, {len(found['channels'])} Indian business podcasts on the list")
    return found["channels"]


def main():
    stop_at = time.time() + 60 * float(os.environ.get("VAULT_MINUTES", "15"))
    seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()
    store = Store("podcast_vault", FIELDS, ["guest_name", "video_url"])
    shows = [[x.strip() for x in l.split("|", 1)] for l in (ROOT / "config" / "vault_channels.txt").read_text(encoding="utf-8").splitlines()
             if "|" in l and not l.lstrip().startswith("#")]
    known = {src for _, src in shows}
    shows += [[n, c] for n, c in discover().items() if c not in known]
    done_file = DATA / "vault_channel_done.json"  # channels fully read: re-check weekly only
    done = json.loads(done_file.read_text()) if done_file.exists() else {}
    for show, src in shows:
        if time.time() - done.get(src, 0) < 7 * 86400:
            continue
        if time.time() > stop_at:
            print("  time budget used; the rest continues next run"); break
        try:
            vids = [(i, t) for i, t in channel_videos(src) if i not in seen]
        except Exception as ex:
            print(f"{show}: listing failed ({ex})"); continue
        n = 0
        for s in range(0, len(vids), 40):
            if time.time() > stop_at:
                break
            batch = vids[s:s + 40]
            res = llm_json(PROMPT.format(show=show, titles="\n".join(f"[{k}] {t}" for k, (_, t) in enumerate(batch))))
            if not res:
                break  # AI unavailable: keep these for next run
            for g in res.get("guests", []):
                k, name = g.get("i"), (g.get("guest_name") or "").strip()
                if isinstance(k, int) and 0 <= k < len(batch) and name and name.lower() not in show.lower():
                    vid, title = batch[k]
                    n += store.add({"found_on": str(date.today()), "podcast": show, "guest_name": name,
                                    "role": g.get("role", ""), "company": g.get("company", ""), "sector": g.get("sector", ""),
                                    "episode_title": title, "video_url": f"https://www.youtube.com/watch?v={vid}"})
            seen.update(v for v, _ in batch)
            time.sleep(3)
        if all(v in seen for v, _ in vids):
            done[src] = time.time()
        print(f"{show}: {len(vids)} unread videos, {n} new guests")
    store.save()
    SEEN.write_text(json.dumps(sorted(seen)))
    done_file.write_text(json.dumps(done))


if __name__ == "__main__":
    main()
