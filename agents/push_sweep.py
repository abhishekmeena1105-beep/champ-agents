"""One-off: post Champ's ranked people list (decrypted sweep.csv) to the Sheet tab 'All People (ranked)'."""
import csv, json, os, urllib.request
rows = list(csv.reader(open("sweep.csv", encoding="utf-8")))
fields, data = rows[0], rows[1:]
hook = os.environ["SHEET_WEBHOOK_URL"]
for s in range(0, len(data), 200):
    body = json.dumps({"secret": os.environ.get("SHEET_WEBHOOK_SECRET", ""), "tab": "All People (ranked)",
                       "fields": fields, "rows": data[s:s + 200]}).encode()
    req = urllib.request.Request(hook, body, {"Content-Type": "application/json"})
    print(urllib.request.urlopen(req, timeout=120).read()[:200].decode("utf-8", "ignore"))
