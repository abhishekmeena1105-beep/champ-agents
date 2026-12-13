"""Front Desk: builds the clean 'Leads' tab (the front page of the Sheet) from Dot Connector's work.
Only the essentials: date, name, designation, company, LinkedIn, score. Email/phone get added later."""
import csv, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import DATA, Store

FIELDS = ["Date", "Name", "Designation", "Company", "LinkedIn", "Score", "Best fit", "Email", "Phone"]


def main():
    src = DATA / "dot_connector.csv"
    if not src.exists():
        print("Front Desk: nothing yet"); return
    store = Store("Leads", FIELDS, ["Name", "Company"])
    rows = sorted(csv.DictReader(src.open(encoding="utf-8")), key=lambda r: -int(r["score"] or 0))
    for r in rows:
        if not r["person"].strip():
            continue
        store.add({"Date": r["found_on"], "Name": r["person"].strip(), "Designation": r["role"].strip(),
                   "Company": r["company"].strip(), "LinkedIn": r["linkedin_url"].strip(), "Score": r["score"],
                   "Best fit": r["fit_offer"], "Email": "", "Phone": ""})
    store.save()


if __name__ == "__main__":
    main()
