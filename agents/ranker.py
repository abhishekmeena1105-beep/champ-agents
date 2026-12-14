"""Ranker: keeps the Sheet tab 'All People (ranked)' as the ONE master list.
Seeds it from Champ's news sweep (data/sweep.csv) and appends every new named person the scouts find,
with a Priority score: owner level 50 / CXO 40 / director 20; +30 for a Rs 100-500 Cr news number,
+25 above, +15 for Rs 10-100 Cr, +5 below; +10 if it fits an offer; + Matchmaker score.
Needs company, person (full name) and designation; rows missing any wait for Dot Connector."""
import csv, re, shutil, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import DATA, Store

TAB = "All People (ranked)"
HN = ["Priority (higher = call first)", "Company", "Company location", "Person", "Designation",
      "Key number (from news)", "Approx ₹ crore", "Sector", "Best fit", "Score (1-10)", "News headline",
      "News link", "Date", "Found by"]
SKIP = re.compile(r"\b(shark tank|guest|host|podcast)\b", re.I)


def money(t):
    m = re.search(r"((?:₹|Rs\.?|INR|\$|USD)\s?[\d,.]+\s?(?:lakh crore|crore|cr|mn|million|bn|billion)?)", t, re.I)
    return m.group(1).strip() if m else ""


def crore(t):
    t = t.replace(",", "")
    m = re.search(r"([\d.]+)\s?(lakh crore|crore|cr\b|mn|million|bn|billion)", t, re.I)
    if not m:
        return None
    v, u = float(m.group(1)), m.group(2).lower()
    return v * 100000 if u == "lakh crore" else v if u in ("crore", "cr") else v * 8.5 if u in ("mn", "million") else v * 8500


def priority(desig, number, news, fit, score):
    d = desig.lower()
    if re.search(r"founder|chairman|chairperson|\bmd\b|managing director|ceo|promoter|owner|cmd|entrepreneur|whole-time", d):
        p = 50
    elif re.search(r"chief|cmo|cbo|cdo|coo|cfo|cto|president", d):
        p = 40
    elif re.search(r"director|vp|vice president|head|partner", d):
        p = 20
    else:
        p = 10
    c = crore(number + " " + news)
    if c is not None:
        p += 30 if 100 <= c <= 500 else 25 if c > 500 else 15 if c >= 10 else 5
    if fit and fit != "None":
        p += 10
    try:
        p += int(score or 0)
    except ValueError:
        pass
    return p, ("" if c is None else round(c))


def main():
    ranked = DATA / f"{TAB}.csv"
    sweep = DATA / "sweep.csv"
    if not ranked.exists() and sweep.exists():
        shutil.copy(sweep, ranked)  # first run: the 501 already on the Sheet count as delivered
    store = Store(TAB, HN, ["Person"])
    norm = lambda row: re.sub(r"[^a-z]", "", str(row.get("Person", "")).lower())  # "V.V. Ravi Kumar" == "VV Ravikumar"
    store._key = norm
    store.seen = {norm(r) for r in csv.DictReader(ranked.open(encoding="utf-8"))} if ranked.exists() else set()
    if sweep.exists():  # later sweeps by Champ: add only the new people
        for r in csv.DictReader(sweep.open(encoding="utf-8")):
            store.add(r)
    crm = DATA / "crm.csv"
    if not crm.exists():
        print("Ranker: no leads yet"); return
    dot = {}
    if (DATA / "dot_connector.csv").exists():
        dot = {r["person"].strip().lower(): r for r in csv.DictReader((DATA / "dot_connector.csv").open(encoding="utf-8"))}
    for r in csv.DictReader(crm.open(encoding="utf-8")):
        person = r["person"].strip()
        x = dot.get(person.lower(), {})
        desig = (x.get("role") or r["role"]).strip()
        company = (x.get("company") or r["company"]).strip()
        if " " not in person or not company or not desig or len(desig) > 60 or SKIP.search(desig):
            continue
        num = money(r["signal"])
        p, cr = priority(desig, num, r["signal"], r["fit_offer"], r["score"])
        store.add({"Priority (higher = call first)": p, "Company": company, "Company location": r["city"],
                   "Person": person, "Designation": desig, "Key number (from news)": num, "Approx ₹ crore": cr,
                   "Sector": r["sector"], "Best fit": r["fit_offer"], "Score (1-10)": r["score"],
                   "News headline": r["signal"][:200], "News link": r["source_link"], "Date": r["found_on"],
                   "Found by": "Cloud agents (" + r["source_agent"] + ")"})
    store.save()
    print(f"Ranker: {len(store.added)} new people added to '{TAB}'")


if __name__ == "__main__":
    main()
