"""Shared helpers for Champ cloud agents: free LLM calls with fallback, dedupe state,
CSV backup and Google Sheet delivery. No secrets in code: everything comes from env vars.

LLM providers are tried in order. Each is OpenAI-compatible:
  GROQ_API_KEY    -> Groq (gpt-oss-120b)
  GEMINI_API_KEY  -> Google AI Studio (gemini-2.5-flash)
  LLM_BASE_URL + LLM_API_KEY (+ LLM_MODEL) -> any other endpoint, e.g. the local FreeLLM router
"""
import csv, json, os, re, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (ChampAgents)"}


def providers():
    out = []
    if os.environ.get("GROQ_API_KEY"):  # fastest free option. Each model has its own free daily quota: rotate.
        for gm in os.environ.get("GROQ_MODELS", "openai/gpt-oss-120b,openai/gpt-oss-20b").split(","):  # 15 Dec: other Groq models answer 404 on this key
            out.append(("https://api.groq.com/openai/v1", os.environ["GROQ_API_KEY"], gm.strip()))
    if os.environ.get("LLM_BASE_URL") and os.environ.get("LLM_API_KEY"):
        out.append((os.environ["LLM_BASE_URL"].rstrip("/"), os.environ["LLM_API_KEY"], os.environ.get("LLM_MODEL", "gpt-oss-120b")))
    if os.environ.get("GEMINI_API_KEY"):
        for gm in os.environ.get("GEMINI_MODELS", "gemini-2.5-flash,gemini-2.5-flash-lite,gemini-2.0-flash,"
                                 "gemini-2.0-flash-lite,gemma-3-27b-it,gemma-3-12b-it").split(","):
            out.append(("https://generativelanguage.googleapis.com/v1beta/openai", os.environ["GEMINI_API_KEY"], gm.strip()))
    if os.environ.get("GITHUB_TOKEN") and os.environ.get("GITHUB_ACTIONS"):
        # Free GitHub Models via the workflow's own token (no API key needed). Each model has its own daily quota: rotate.
        for gm in os.environ.get("GH_MODELS", "openai/gpt-4.1-mini,openai/gpt-4o-mini,meta/Llama-3.3-70B-Instruct,"
                                 "mistral-ai/mistral-small-2503,openai/gpt-4.1,deepseek/DeepSeek-V3-0324,xai/grok-3-mini,"
                                 "meta/Llama-4-Scout-17B-16E-Instruct,microsoft/Phi-4,openai/gpt-4.1-nano").split(","):
            out.append(("https://models.github.ai/inference", os.environ["GITHUB_TOKEN"], gm.strip()))
    # Keyless free AI (public data only): Pollinations anonymous tier, slow (1 reply / 45 s): last resort
    out.append(("https://text.pollinations.ai/openai", "", os.environ.get("POLLINATIONS_MODEL", "openai-fast")))
    if not out:  # unreachable now (keyless provider always present)
        raise SystemExit("No LLM key set (GROQ_API_KEY, GEMINI_API_KEY or LLM_BASE_URL/LLM_API_KEY).")
    return out


_dead = set()  # (base, model) that hit a daily limit this run: skip them
STATS = {}  # model -> [ok, failed] this run, printed by llm_report()


def _kill(base, model, why):
    if (base, model) not in _dead:
        _dead.add((base, model)); print(f"  AI {model}: switched off for this run ({why[:140]})")


def llm_report():
    if STATS:
        print("  AI usage this run: " + ", ".join(f"{m} {v[0]} ok/{v[1]} failed" for m, v in STATS.items()))


def health():
    """Ask every free model one tiny question and print which ones answer (shows up in the run log)."""
    if os.environ.get("GROQ_API_KEY"):
        try:
            req = urllib.request.Request("https://api.groq.com/openai/v1/models",
                                         headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"], **UA})
            ids = [m["id"] for m in json.loads(urllib.request.urlopen(req, timeout=30).read())["data"]]
            print("  health: Groq models on this key: " + ", ".join(sorted(ids)))
        except Exception as ex:
            print(f"  health: could not list Groq models ({ex})")
    print("  health: Gemini key " + ("set" if os.environ.get("GEMINI_API_KEY") else "NOT SET (add GEMINI_API_KEY secret)"))
    for base, key, model in providers():
        global _dead
        saved = set(_dead); _dead = {(b, m) for b, _, m in providers() if (b, m) != (base, model)}
        ok = llm_json('Reply with only this JSON: {"ok": 1}', 300).get("ok") == 1
        _dead = saved if ok else saved | {(base, model)}
        print(f"  health: {model}: {'OK' if ok else 'NOT WORKING'}")


def llm_json(prompt, max_tokens=3000):
    """Ask free models in order; skip any that is out of quota; return the parsed JSON object from the reply."""
    import urllib.error
    last = None
    for base, key, model in providers():
        if (base, model) in _dead:
            continue
        for attempt in range(3):
            try:
                payload = {"model": model, "temperature": 0, "max_tokens": max_tokens,
                           "messages": [{"role": "user", "content": prompt}]}
                if "gpt-oss" in model and "groq" in base:
                    # reasoning models spend tokens thinking: keep thinking short and leave room for the answer
                    payload["reasoning_effort"] = "low"; payload["max_tokens"] = max(max_tokens, 1500)
                body = json.dumps(payload).encode()
                url = base if base.endswith("/openai") else base + "/chat/completions"
                headers = {"Content-Type": "application/json", **UA}
                if key:
                    headers["Authorization"] = f"Bearer {key}"
                req = urllib.request.Request(url, body, headers)
                raw = urllib.request.urlopen(req, timeout=120).read()
                try:
                    reply = json.loads(raw)["choices"][0]["message"]["content"] or ""
                except Exception:
                    raise ValueError("reply was not JSON: " + raw[:80].decode("utf-8", "ignore"))
                reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S)
                m = re.search(r"\{.*\}", reply, re.S)
                if m:
                    STATS.setdefault(model, [0, 0])[0] += 1
                    return json.loads(m.group(0))
                last = f"{model}: no JSON in reply"; STATS.setdefault(model, [0, 0])[1] += 1
                break
            except urllib.error.HTTPError as ex:
                detail = ex.read()[:300].decode("utf-8", "ignore")
                last = f"{model}: HTTP {ex.code} {detail[:120]}"
                if ex.code == 429 and re.search(r"per day|TPD|RPD|daily|ByDay|86400", detail, re.I):
                    _kill(base, model, "daily free limit reached"); break
                if ex.code in (429, 500, 502, 503) and attempt < 2:
                    wait = re.search(r"try again in ([0-9.]+)s", detail)
                    time.sleep(min(float(wait.group(1)) + 1, 30) if wait else 10 * (attempt + 1)); continue
                STATS.setdefault(model, [0, 0])[1] += 1
                if ex.code in (400, 401, 403, 404, 413):
                    _kill(base, model, f"HTTP {ex.code} {detail}")
                break
            except Exception as ex:  # timeout / bad JSON: one quick retry, then next model
                last = f"{model}: {ex}"
                if attempt < 1:
                    time.sleep(5); continue
                STATS.setdefault(model, [0, 0])[1] += 1
                if "not JSON" in str(ex):
                    _kill(base, model, str(ex))
                break
    print(f"  all providers failed: {last}")
    return {}


def fetch(url, timeout=30):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()


def linkedin_search(name, company):
    q = urllib.parse.quote(f"{name} {company} site:linkedin.com/in")
    return f"https://www.google.com/search?q={q}"


class Store:
    """Dedupe + CSV backup + optional Google Sheet webhook for one agent."""

    def __init__(self, agent, fields, key_fields):
        self.agent, self.fields, self.key_fields = agent, fields, key_fields
        self.csv = DATA / f"{agent}.csv"
        self.seen = set()
        if self.csv.exists():
            with self.csv.open(encoding="utf-8") as f:
                self.seen = {self._key(r) for r in csv.DictReader(f)}
        self.new = []      # rows not yet delivered
        self.added = []    # every row added this run
        self.last_flush = time.time()

    def _key(self, row):
        return "|".join(str(row.get(k, "")).strip().lower() for k in self.key_fields)

    def add(self, row):
        k = self._key(row)
        if not k.strip("|") or k in self.seen:
            return False
        self.seen.add(k)
        clean = {f: row.get(f, "") for f in self.fields}
        self.new.append(clean); self.added.append(clean)
        if time.time() - self.last_flush > float(os.environ.get("FLUSH_SECONDS", "600")):
            self.save()  # deliver to the Sheet every ~10 minutes, not only at the end
        return True

    def save(self):
        self.last_flush = time.time()
        if not self.new:
            return
        first = not self.csv.exists()
        with self.csv.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, self.fields)
            if first:
                w.writeheader()
            w.writerows(self.new)
        print(f"{self.agent}: {len(self.new)} new rows saved to {self.csv.name}")
        hook = os.environ.get("SHEET_WEBHOOK_URL")
        if hook:
            body = json.dumps({"secret": os.environ.get("SHEET_WEBHOOK_SECRET", ""), "tab": self.agent,
                               "fields": self.fields, "rows": [[r[f] for f in self.fields] for r in self.new]}).encode()
            try:
                req = urllib.request.Request(hook, body, {"Content-Type": "application/json"})
                print("  sheet:", urllib.request.urlopen(req, timeout=60).read()[:200].decode("utf-8", "ignore"))
            except Exception as ex:
                print(f"  sheet delivery failed: {ex}")
        self.new = []


_DEAD = {}  # engine -> time it may be used again (after a 403/429 rate limit)


def _clean(s):
    import html as _h
    return re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def _ddg_lite(query, n, ua):
    req = urllib.request.Request("https://lite.duckduckgo.com/lite/",
                                 urllib.parse.urlencode({"q": query, "kl": "in-en"}).encode(), ua)
    page = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    links = re.findall(r'<a[^>]+href="([^"]+)"[^>]*class=.result-link.[^>]*>(.*?)</a>', page, re.S)
    snips = re.findall(r"class='result-snippet'>(.*?)</td>", page, re.S)
    return [{"title": _clean(t), "url": u, "snippet": _clean(snips[i]) if i < len(snips) else ""}
            for i, (u, t) in enumerate(links[:n])]


def _ddg_html(query, n, ua):
    req = urllib.request.Request("https://html.duckduckgo.com/html/",
                                 urllib.parse.urlencode({"q": query, "kl": "in-en"}).encode(), ua)
    page = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    out = []
    for u, t in re.findall(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', page, re.S)[:n]:
        m = re.search(r"uddg=([^&]+)", u)
        out.append({"title": _clean(t), "url": urllib.parse.unquote(m.group(1)) if m else u, "snippet": ""})
    snips = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', page, re.S)
    for i, s in enumerate(snips[:len(out)]):
        out[i]["snippet"] = _clean(s)
    return out


def _gnews(query, n, ua):
    q = re.sub(r"\bsite:\S+", "", query).replace("founder CEO", "founder OR CEO OR director").strip()
    url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q) + "&hl=en-IN&gl=IN&ceid=IN:en"
    x = urllib.request.urlopen(urllib.request.Request(url, headers=ua), timeout=30).read().decode("utf-8", "ignore")
    out = []
    for item in re.findall(r"<item>(.*?)</item>", x, re.S)[:n]:
        t = re.search(r"<title>(.*?)</title>", item, re.S); l = re.search(r"<link>(.*?)</link>", item, re.S)
        d = re.search(r"<pubDate>(.*?)</pubDate>", item)
        out.append({"title": _clean(t.group(1)) if t else "", "url": l.group(1).strip() if l else "",
                    "snippet": "news" + (", " + d.group(1)[5:16] if d else "")})
    return out


def _bing(query, n, ua):
    query = re.sub(r"\bsite:linkedin\.com/in\b", "linkedin", query)  # Bing RSS ignores site:, so ask for LinkedIn in words
    url = "https://www.bing.com/search?format=rss&cc=IN&setlang=en-IN&q=" + urllib.parse.quote(query)
    x = urllib.request.urlopen(urllib.request.Request(url, headers=ua), timeout=30).read().decode("utf-8", "ignore")
    out = []
    for item in re.findall(r"<item>(.*?)</item>", x, re.S)[:n]:
        t = re.search(r"<title>(.*?)</title>", item, re.S); l = re.search(r"<link>(.*?)</link>", item, re.S)
        d = re.search(r"<description>(.*?)</description>", item, re.S)
        out.append({"title": _clean(t.group(1)) if t else "", "url": l.group(1).strip() if l else "",
                    "snippet": _clean(d.group(1)) if d else ""})
    return out


ENGINES = [("ddg_lite", _ddg_lite), ("bing", _bing), ("google_news", _gnews)]
_LAST = {}  # engine -> last call time: at least ~6-10 s between calls to the same engine, so we are not blocked
_TURN = [0]  # rotate the starting engine so the load is spread across all of them
ENGINE_HITS = {}


def web_search(query, max_results=10):
    """Free keyless web search with fallback: DuckDuckGo lite -> Google News RSS.
    An engine that rate-limits us (403/429) is rested for 10 minutes. Public pages only."""
    ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
          "Accept-Language": "en-IN,en;q=0.9"}
    k = _TURN[0] % len(ENGINES); _TURN[0] += 1
    for name, fn in ENGINES[k:] + ENGINES[:k]:
        if _DEAD.get(name, 0) > time.time():
            continue
        import random
        gap = _LAST.get(name, 0) + random.uniform(6, 10) - time.time()
        if gap > 0:
            time.sleep(gap)
        _LAST[name] = time.time()
        try:
            out = fn(query, max_results, ua)
            if out:
                ENGINE_HITS[name] = ENGINE_HITS.get(name, 0) + 1
                return out
        except urllib.error.HTTPError as ex:
            if ex.code in (403, 429, 202):
                _DEAD[name] = time.time() + 900; print(f"  search: {name} rate-limited ({ex.code}); resting it 15 min, using the others")
        except Exception as ex:
            print(f"  search error ({name}): {ex}")
    return []
