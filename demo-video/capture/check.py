"""Lists every lesson and tests whether each quiz quote really appears in the paper."""
import json, re, sys, urllib.request, difflib
sys.path.insert(0, "app-copy")
from backend import api
squash = lambda t: re.sub(r"[^a-z0-9]+", "", t.lower())
paper = squash(api.read_pdf(open("paper.pdf", "rb").read())["text"])
s = json.load(urllib.request.urlopen("http://127.0.0.1:8030/state"))
print("short by", s["objective"]["shortfall_hours"], "| failed or backup:", [(t["kind"], t["concept"], t["status"], t["retries"]) for t in s["tasks"] if t["status"] != "done" or t["used_fallback"] or t["retries"]])
print("rewrites:", [l["message"] for l in s["logs"] if "Regenerat" in l["message"] or "Discard" in l["message"]])
print("approvals:", [(a["kind"], a["status"], a["summary"]) for a in s["approvals"]])
for c in s["concepts"]:
    src = squash(" ".join(x["title"] + x["snippet"] for x in s["sources"] if x["concept"] == c["name"]))
    found = ["paper" if squash(q["evidence"]) in paper else "reference" if squash(q["evidence"]) in src else "NOT FOUND: " + q["evidence"][:150] for q in c["quiz"] or []]
    print(f"\n{c['id']} {c['name']} | needs {c['prereqs']} | {c['hours']}h imp {c['importance']} | verified {c['quiz_verified']} {c['quiz_flags']} | {len(c['lesson'].split())} words | refs {[x['title'][:60] for x in s['sources'] if x['concept']==c['name']]}")
    print("  quotes:", found); print("  ", (c["lesson"] or "")[:260].replace("\n", " "))
