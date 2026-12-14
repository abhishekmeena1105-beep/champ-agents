"""Master list sync: merges every agent's people into one clean outreach list.

Run after each "Champ agents" run. Reads the unlocked data folder, builds the full
master list (company first, short Indian-rupee numbers, A/B/C tiers), then appends
only people not sent before to the "Master list" tab and one row to "Sweep log".

  python master_sync.py <data_dir> <state.json> [--local out.json]
"""
import csv, json, os, re, sys, urllib.parse, urllib.request, datetime, collections

USD = 88.0
HERE = os.path.dirname(os.path.abspath(__file__))
CITY = json.load(open(os.path.join(HERE, "..", "config", "cities.json"), encoding="utf-8"))
TAB, LOG_TAB = "Master list", "Sweep log"
HEAD = ["Company", "Person", "Designation", "Location", "LinkedIn", "Key number (₹)", "Best for", "Tier",
        "Priority", "Sector", "Why (news)", "News", "Found by", "Added on", "LinkedIn URL", "News URL"]
LOG_HEAD = ["Run (IST)", "New people", "Total in master", "New tier A", "New AKKH", "New Vartalaap",
            "New ZebraLearn", "From news sweep", "From podcasts", "From headlines", "From lists", "Other"]
FIT = {"Vartalaap": "Vartalaap", "AKKH Feature": "Aap Karte Kya Ho", "ZebraLearn Book": "ZebraLearn (book)",
       "ZebraLearn PR": "ZebraLearn (PR)", "Music Backline": "Music Backline"}
SRC = {"podcast vault": "Podcasts", "mic drop": "Podcasts", "headline hawk": "Headlines",
       "list hunter": "Award & rank lists", "dot connector": "Dot Connector", "champ news sweep": "News sweep"}


ACR = {"CEO", "CFO", "CMO", "COO", "CTO", "MD", "CMD", "VP", "HR", "AI", "CBO", "CHRO", "SVP", "EVP", "CXO"}


def src_label(s):
    s = (s or "").lower()
    for k, v in SRC.items():
        if k in s:
            return v
    return "Other"


def city(co):
    c = co.lower()
    for k, v in CITY.items():
        if k.lower() in c:
            return v
    return ""


def crore(text):
    """Return an amount in ₹ crore found in text, or None."""
    t = (text or "").replace(",", "").replace("₹", "Rs ")
    m = re.search(r"(Rs\.?|INR|US\$|\$|USD)\s?([\d.]+)\s?(lakh crore|lakh cr|crore|cr\b|lakh|lac|billion|bn|million|mn)?", t, re.I) \
        or re.search(r"()([\d.]+)\s?(lakh crore|crore|cr\b)", t, re.I)
    if not m:
        return None
    try:
        v = float(m.group(2))
    except ValueError:
        return None
    usd = "$" in m.group(1) or "USD" in m.group(1).upper()
    u = (m.group(3) or "").lower()
    if u.startswith("lakh c"):
        return v * 1e5
    if u in ("crore", "cr"):
        return v
    if u in ("lakh", "lac"):
        return v / 100
    if u in ("billion", "bn"):
        return v * 1e9 * USD / 1e7 if usd else None
    if u in ("million", "mn"):
        return v * 1e6 * USD / 1e7 if usd else None
    return None


def fmt(cr):
    if not cr or cr <= 0:
        return ""
    if cr >= 1e5:
        return f"{round(cr / 1e5, 1):g} L Cr"
    if cr >= 10:
        return f"{round(cr)} Cr"
    if cr >= 1:
        return f"{round(cr, 1):g} Cr"
    return f"{round(cr * 100):g} L"


def guess_fit(role, sector):
    r = (role or "").lower()
    if re.search(r"marketing|cmo|digital|business officer|cbo|growth|brand|commercial|revenue|customer", r):
        return "Vartalaap"
    if re.search(r"partner|venture|author|investor", r) or re.search(r"vc|venture|book", (sector or "").lower()):
        return "ZebraLearn (book)"
    return "Aap Karte Kya Ho"


def priority(role, cr, fit, score):
    d = (role or "").lower()
    if re.search(r"founder|chairman|chairperson|\bmd\b|managing director|ceo|promoter|owner|cmd|entrepreneur", d):
        p = 50
    elif re.search(r"chief|cmo|cbo|cdo|coo|cfo|cto|chro|president", d):
        p = 40
    elif re.search(r"director|vp|vice president|head|partner", d):
        p = 20
    else:
        p = 10
    if cr:
        p += 30 if 100 <= cr <= 500 else 25 if cr > 500 else 15 if cr >= 10 else 5
    if fit:
        p += 10
    try:
        p += int(float(score or 0))
    except ValueError:
        pass
    return p


def key(person):
    return re.sub(r"[^a-z]", "", (person or "").lower())


def read(path):
    if not os.path.exists(path):
        return []
    return list(csv.DictReader(open(path, encoding="utf-8")))


def build(D):
    li = {}
    for r in read(f"{D}/dot_connector.csv"):
        if "linkedin.com/in/" in r.get("linkedin_url", ""):
            li[key(r["person"])] = r["linkedin_url"]
    people = collections.OrderedDict()

    def add(co, person, role, loc, number_text, fit, score, sector, why, link, found_by, added):
        person = (person or "").split(",")[0].split(" & ")[0].strip()
        co = (co or "").strip()
        if not co and "," in (role or ""):
            co = role.split(",")[-1].strip(); role = role.rsplit(",", 1)[0].strip()
        if not person or not co or len(person) < 3 or co.lower() in ("(not named)", "n/a", "unknown", "none"):
            return
        if len(role or "") > 60:
            m = re.search(r"(co-founder|founder|ceo|chairman|managing director|entrepreneur)", role, re.I)
            role = m.group(1).title() if m else "Entrepreneur"
        if role and (role.islower() or role.isupper()):
            role = " ".join(w.upper() if w.upper() in ACR else w.capitalize() for w in role.split(" "))
        k = key(person)
        if not k or k in people:
            return
        cr = crore(number_text)
        fit = FIT.get(fit, fit) if fit and fit != "None" else ""
        best = fit or guess_fit(role, sector)
        p = priority(role, cr, fit, score)
        url = li.get(k) or "https://www.linkedin.com/search/results/people/?keywords=" + urllib.parse.quote(f"{person} {co}")
        people[k] = {"Company": co, "Person": person, "Designation": role or "", "Location": loc or city(co),
                     "Key number (₹)": fmt(cr), "Best for": best, "Tier": "A" if p >= 70 else "B" if p >= 50 else "C",
                     "Priority": p, "Sector": sector or "", "Why (news)": (why or "")[:220], "Found by": found_by,
                     "Added on": added or "", "LinkedIn URL": url, "News URL": link or ""}

    for r in read(f"{D}/sweep.csv"):
        add(r["Company"], r["Person"], r["Designation"], r["Company location"],
            (r["Key number (from news)"] or "") + " " + (f'{r["Approx ₹ crore"]} crore' if r.get("Approx ₹ crore") else ""),
            r["Best fit"], r["Score (1-10)"], r["Sector"], r["News headline"], r["News link"], src_label(r["Found by"]),
            "2026-12-14")
    for r in read(f"{D}/crm.csv"):
        add(r["company"], r["person"], r["role"], r["city"], r["signal"], r["fit_offer"], r["score"], r["sector"],
            r["signal"], r["source_link"], src_label(r["source_agent"]), r["found_on"])
    for r in read(f"{D}/headline_hawk.csv"):
        add(r["company"], r["decision_maker"], "Founder / decision maker", r["city"], r["amount"] + " " + r["title"], "",
            0, r["sector"], r["headline"], r["link"], "Headlines", r["found_on"])
    for r in read(f"{D}/list_hunter.csv"):
        add(r["company"], r["person"], r["designation"], "", r["note"], "", 0, r["sector"],
            f'{r["list_name"]}: {r["note"]}', r["source_url"], "Award & rank lists", r["found_on"])
    for f in ("podcast_vault.csv", "mic_drop.csv"):
        for r in read(f"{D}/{f}"):
            add(r["company"], r["guest_name"], r["role"], "", r["episode_title"], "", 0, r["sector"],
                f'Guest on {r["podcast"]}: {r["episode_title"]}', r["video_url"], "Podcasts", r["found_on"])
    for r in read(f"{D}/dot_connector.csv"):
        add(r["company"], r["person"], r["role"], "", r["signal"], r["fit_offer"], r["score"], "", r["signal"],
            r["evidence_link"], "Dot Connector", r["found_on"])
    rows = sorted(people.values(), key=lambda x: (-x["Priority"], x["Company"].lower()))
    return rows


def sheet_row(r):
    def link(u, label):
        return f'=HYPERLINK("{u}","{label}")' if u else ""
    out = []
    for h in HEAD:
        if h == "LinkedIn":
            out.append(link(r["LinkedIn URL"], "LinkedIn profile" if "/in/" in r["LinkedIn URL"] else "Find on LinkedIn"))
        elif h == "News":
            out.append(link(r["News URL"], "Open"))
        else:
            out.append(r[h])
    return out


def post(tab, fields, rows):
    url, secret = os.environ.get("SHEET_WEBHOOK_URL"), os.environ.get("SHEET_WEBHOOK_SECRET")
    if not url:
        print("no webhook; skipped", tab); return
    for i in range(0, len(rows), 300):
        body = json.dumps({"secret": secret, "tab": tab, "fields": fields, "rows": rows[i:i + 300]}).encode()
        req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
        print(urllib.request.urlopen(req, timeout=120).read()[:80].decode(), "->", tab)


def main():
    D, state_path = sys.argv[1], sys.argv[2]
    rows = build(D)
    if "--local" in sys.argv:
        json.dump([HEAD] + [[r.get(h, "") for h in HEAD] for r in rows],
                  open(sys.argv[sys.argv.index("--local") + 1], "w", encoding="utf-8"), ensure_ascii=False)
        print(len(rows), "people built locally"); return
    state = json.load(open(state_path)) if os.path.exists(state_path) else {"sent": []}
    sent = set(state["sent"])
    new = [r for r in rows if key(r["Person"]) not in sent]
    if new:
        post(TAB, HEAD, [sheet_row(r) for r in new])
    c = collections.Counter(r["Found by"] for r in new)
    now = (datetime.datetime.utcnow() + datetime.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %H:%M")
    log = [now, len(new), len(sent) + len(new), sum(r["Tier"] == "A" for r in new),
           sum(r["Best for"] == "Aap Karte Kya Ho" for r in new), sum(r["Best for"] == "Vartalaap" for r in new),
           sum(r["Best for"].startswith("ZebraLearn") for r in new), c["News sweep"], c["Podcasts"], c["Headlines"],
           c["Award & rank lists"], sum(v for k, v in c.items() if k not in ("News sweep", "Podcasts", "Headlines", "Award & rank lists"))]
    post(LOG_TAB, LOG_HEAD, [log])
    state["sent"] = sorted(sent | {key(r["Person"]) for r in new})
    json.dump(state, open(state_path, "w"))
    print(f"master: {len(new)} new people added, {len(state['sent'])} total")


if __name__ == "__main__":
    main()
