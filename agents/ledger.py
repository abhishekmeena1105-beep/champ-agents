"""The Ledger + Matchmaker: merges every scout's new leads into one CRM list (deduped by person+company),
then Matchmaker scores each lead 1-10 and tags the best-fit client offer. Runs after the scouts."""
import csv, json, os, sys, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from datetime import date
from common import ROOT, DATA, Store, llm_json

FIELDS = ["score", "fit_offer", "why_fit", "person", "role", "company", "sector", "city", "signal",
          "source_agent", "source_link", "linkedin_search", "found_on", "stage", "next_action", "next_date"]
STATE = DATA / "ledger_state.json"
PENDING = DATA / "ledger_pending.json"  # leads whose scoring failed; retried next run


def scout_rows():
    """Yield new unified rows from each scout CSV, from where the last run stopped."""
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    for agent in ("mic_drop", "headline_hawk", "podcast_vault", "list_hunter"):
        f = DATA / f"{agent}.csv"
        if not f.exists():
            continue
        rows = list(csv.DictReader(f.open(encoding="utf-8")))
        for r in rows[state.get(agent, 0):]:
            if agent == "mic_drop":
                yield {"person": r["guest_name"], "role": r["role"], "company": r["company"], "sector": r["sector"],
                       "city": "", "signal": f"Guest on {r['podcast']}: {r['episode_title']}"[:300],
                       "source_agent": "Mic Drop", "source_link": r["video_url"],
                       "linkedin_search": r["linkedin_search"], "found_on": r["found_on"]}
            elif agent == "podcast_vault":
                yield {"person": r["guest_name"], "role": r["role"], "company": r["company"], "sector": r["sector"],
                       "city": "", "signal": f"Guest on {r['podcast']}: {r['episode_title']}"[:300],
                       "source_agent": "Podcast Vault", "source_link": r["video_url"],
                       "linkedin_search": "", "found_on": r["found_on"]}
            elif agent == "list_hunter":
                yield {"person": r["person"], "role": r["designation"], "company": r["company"], "sector": r["sector"],
                       "city": "", "signal": f"{r['list_name']}: {r['note']}"[:300],
                       "source_agent": "List Hunter", "source_link": r["source_url"],
                       "linkedin_search": "", "found_on": r["found_on"]}
            else:
                yield {"person": r["decision_maker"], "role": r["title"], "company": r["company"], "sector": r["sector"],
                       "city": r["city"], "signal": f"{r['trigger']} {r['amount']} - {r['headline']}".strip()[:300],
                       "source_agent": "Headline Hawk", "source_link": r["link"],
                       "linkedin_search": r["linkedin_search"], "found_on": r["found_on"]}
        state[agent] = len(rows)
    STATE.write_text(json.dumps(state))


PROMPT = """You are Matchmaker, lead qualifier for a freelance growth operator in India
who sells these client offers:
{offers}

Score each lead 1-10 for how likely it is to buy ONE of these offers soon (fit, budget signal, timing, reachability
of a named decision maker). Score highest when the named person is the decision maker the offer names (owner/founder, or the WhatsApp/digital head).
No named person = max 6. Foreign-only = max 3. Government bodies = max 3, but a sitting MLA/MP with a cabinet post can fit ZebraLearn Book. Pick the single best offer
(or "None"). Give a one-line reason using only the facts given. Return JSON only:
{{"leads":[{{"i":<number>,"score":<1-10>,"fit_offer":"","why_fit":""}}]}}

Leads:
{leads}"""


def main():
    raw = os.environ.get("OFFERS_TEXT") or (DATA / "offers.txt").read_text(encoding="utf-8")
    offers = "\n".join(l for l in raw.splitlines()
                       if "|" in l and not l.startswith("#"))
    store = Store("crm", FIELDS, ["person", "company"])
    pending = json.loads(PENDING.read_text(encoding="utf-8")) if PENDING.exists() else []
    fresh = pending + [r for r in scout_rows() if (r["company"] or r["person"])]
    retry = []
    todo = []
    for r in fresh:
        key = "|".join([r["person"].strip().lower(), r["company"].strip().lower()])
        if key not in store.seen and key not in {store._key(t) for t in todo}:
            todo.append(r)
    stop_at = time.time() + 60 * float(os.environ.get("LEDGER_MINUTES", "20"))
    for s in range(0, len(todo), 15):
        batch = todo[s:s + 15]
        if time.time() > stop_at:  # out of time: keep the rest for next run
            retry.extend(batch); continue
        text = "\n".join(f"[{i}] {r['person'] or '(no name)'} | {r['role']} | {r['company']} | {r['sector']} | {r['signal']}"
                         for i, r in enumerate(batch))
        res = {x.get("i"): x for x in llm_json(PROMPT.format(offers=offers, leads=text)).get("leads", []) if isinstance(x, dict)}
        for i, r in enumerate(batch):
            m = res.get(i)
            if not m or not isinstance(m.get("score"), int):
                retry.append(r); continue
            score = m.get("score", "")
            r.update(score=score, fit_offer=m.get("fit_offer", ""), why_fit=m.get("why_fit", ""), stage="New",
                     next_action="Find contact + research" if isinstance(score, int) and score >= 7 else "Park",
                     next_date=str(date.today()) if isinstance(score, int) and score >= 7 else "")
            store.add(r)
    store.save()
    PENDING.write_text(json.dumps(retry, ensure_ascii=False), encoding="utf-8")
    if retry:
        print(f"Matchmaker: {len(retry)} leads could not be scored now; will retry next run")
    hot = [r for r in store.added if isinstance(r["score"], int) and r["score"] >= 7]
    print(f"Matchmaker: {len(store.added)} leads scored, {len(hot)} hot (7+)")


if __name__ == "__main__":
    main()
