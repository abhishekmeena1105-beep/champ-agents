"""Dot Connector: for every hot CRM lead (score 7+), finds the decision maker's name, role and public
LinkedIn profile using free public web search (no LinkedIn login, read-only). Runs after The Ledger."""
import csv, json, os, sys, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import urllib.parse
from common import llm_report, DATA, ENGINE_HITS, Store, llm_json, web_search

LEAD_FIELDS = ["Date", "Name", "Designation", "Company", "LinkedIn", "Score", "Best fit", "Email", "Phone"]
FIELDS = ["score", "fit_offer", "company", "person", "role", "linkedin_url", "co_founders", "company_website",
          "confidence", "evidence_link", "signal", "found_on"]
STATE = DATA / "dot_state.json"  # {lead_key: attempts}; "done" once connected
HOT = 1  # research EVERY lead, best scores first, no cap
MAX_TRIES = 3

PROMPT = """You are Dot Connector, a careful researcher. From the search results below ONLY, identify the best
decision maker to pitch at the company (founder, co-founder, CEO or MD; prefer the person already named if the
results confirm them). Never invent a name or URL. linkedin_url must be a linkedin.com/in/ URL copied exactly
from the results and must belong to that person at that company, else "". confidence: High (name + role + company
all confirmed in results), Medium (partly), Low (guess). Return JSON only:
Set indian_business to false if the person or company is not an Indian business (foreign-only, government,
politician, celebrity). Return JSON only:
{{"indian_business":true,"person":"","role":"","linkedin_url":"","co_founders":"names, comma separated","company_website":"","confidence":"","evidence_link":"url from results"}}

Lead: company="{company}", named person="{person}", signal="{signal}"

Search results:
{results}"""


def main():
    crm = DATA / "crm.csv"
    if not crm.exists():
        print("Dot Connector: no CRM yet"); return
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if state.get("_v") != 2:  # search was blocked before 15 Dec: those failed tries don't count, retry them all
        state = {k: v for k, v in state.items() if v == "done"}; state["_v"] = 2
    store = Store("dot_connector", FIELDS, ["company", "person"])
    front = Store("Leads", LEAD_FIELDS, ["Name", "Company"])  # live front page, filled as names are found
    leads = [r for r in csv.DictReader(crm.open(encoding="utf-8"))
             if r["score"].isdigit() and int(r["score"]) >= HOT]
    todo = []
    for r in leads:
        key = f"{r['person'].strip().lower()}|{r['company'].strip().lower()}"
        if state.get(key) != "done" and int(state.get(key, 0) or 0) < MAX_TRIES:
            todo.append((key, r))
    todo.sort(key=lambda t: -int(t[1]["score"]))
    stop_at = time.time() + 60 * float(os.environ.get("DOT_MINUTES", "30"))
    found = with_li = 0
    print(f"Dot Connector: {len(leads)} leads scored {HOT}+, {len(todo)} to research")
    for key, r in todo:
        if time.time() > stop_at:
            print("  time budget used; the rest continues next run"); break
        who = r["person"].strip()
        queries = [f"{who} {r['company']} founder CEO" if who else f"{r['company']} founder CEO India",
                   f"{who or r['company'] + ' founder'} {r['company']} site:linkedin.com/in"]
        results = []
        for q in queries:
            results += web_search(q, 8)
        if not results:
            continue  # search outage, not the lead's fault: don't burn a try
        text = "\n".join(f"- {x['title']} | {x['url']} | {x['snippet'][:300]}" for x in results)
        m = llm_json(PROMPT.format(company=r["company"], person=who, signal=r["signal"][:200], results=text), 800)
        if m.get("indian_business") is False:
            state[key] = "done"; continue
        if not m.get("person"):
            state[key] = int(state.get(key, 0) or 0) + 1; continue
        urls = {x["url"] for x in results}
        li = m.get("linkedin_url", "")
        if li and (li not in urls or "linkedin.com/in/" not in li):
            li = ""  # reject anything not seen in the results
        if not li:  # no public profile in the results: give a one-click LinkedIn people search instead
            li = "https://www.linkedin.com/search/results/people/?keywords=" + urllib.parse.quote(f"{m['person'].strip()} {r['company'].strip()}")
        ev = m.get("evidence_link", "") if m.get("evidence_link", "") in urls else ""
        store.add({"score": r["score"], "fit_offer": r["fit_offer"], "company": r["company"], "person": m["person"],
                   "role": m.get("role", ""), "linkedin_url": li, "co_founders": m.get("co_founders", ""),
                   "company_website": m.get("company_website", ""), "confidence": m.get("confidence", ""),
                   "evidence_link": ev, "signal": r["signal"], "found_on": r["found_on"]})
        front.add({"Date": r["found_on"], "Name": m["person"].strip(), "Designation": m.get("role", "").strip(),
                   "Company": r["company"].strip(), "LinkedIn": li, "Score": r["score"], "Best fit": r["fit_offer"]})
        state[key] = "done"
        if found % 10 == 9:
            STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
        found += 1; with_li += "linkedin.com/in/" in li
    print(f"Dot Connector: {found} decision makers found, {with_li} with a LinkedIn profile (rest get a LinkedIn search link); engines used: {ENGINE_HITS}")
    llm_report()
    store.save(); front.save()
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")


if __name__ == "__main__":
    main()
