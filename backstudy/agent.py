import json, time
import db, llm

PASS, MAX_RETRIES = 0.67, 3

def start(paper, days, hours_per_day):
    db.reset()
    for key, value in dict(paper=paper, deadline=days, hpd=hours_per_day, day=0).items():
        db.put(key, value)
    db.add_task("extract")
    db.log("Objective received. Queued concept extraction.")

def concepts():
    rows = db.run("select * from concepts order by pos")
    for r in rows:
        r["prereqs"] = json.loads(r["prereqs"])
    return rows

def plan():
    """Give each unfinished concept a due day; propose a skip if time runs short."""
    day, deadline, hpd = db.get("day"), db.get("deadline"), db.get("hpd")
    todo = [c for c in concepts() if not c["skipped"] and c["mastery"] < PASS]
    used = 0
    for c in todo:  # stored order already respects prerequisites
        used += c["hours"]
        due = day + int((used - 0.01) // hpd)
        db.run("update concepts set due=? where name=?", (min(due, max(day, deadline - 1)), c["name"]))
    short = used - max(deadline - day, 0) * hpd
    proposal = None
    if short > 0:
        active = [c for c in concepts() if not c["skipped"]]
        needed = {p for c in active for p in c["prereqs"]}
        leaves = [c for c in todo if c["name"] not in needed]
        if leaves:
            proposal = min(leaves, key=lambda c: c["importance"])["name"]
    if proposal and proposal != db.get("proposal"):
        db.log(f"Short by {short:.1f} h. Asking approval to skip '{proposal}'.")
    db.put("proposal", proposal)
    db.put("short", max(short, 0))

def approve_skip():
    name = db.get("proposal")
    db.run("update concepts set skipped=1 where name=?", (name,))
    db.log(f"Approved: skipped '{name}'.")
    db.put("proposal", None)
    plan()

def do_extract():
    seen = []
    for item in llm.extract(db.get("paper")):
        name = item["name"].strip()
        if name in seen:
            continue
        prereqs = [p for p in item["prereqs"] if p in seen]  # earlier only, so no cycles
        db.run("insert or replace into concepts(name,pos,prereqs,importance,hours) values(?,?,?,?,?)",
               (name, len(seen), json.dumps(prereqs), int(item["importance"]), float(item["hours"])))
        seen.append(name)
    if not seen:
        raise ValueError("No concepts found")
    ids = {}
    for c in concepts():
        db.add_task("lesson", c["name"], [ids[p] for p in c["prereqs"]])
        ids[c["name"]] = db.run("select max(id) as id from tasks")[0]["id"]
    plan()
    db.log(f"Found {len(seen)} concepts and built the plan.")

def do_lesson(name):
    pack = llm.study_pack(name, db.get("paper"))
    db.run("update concepts set lesson=?, quiz=? where name=?",
           (pack["lesson"], json.dumps(pack["quiz"]), name))
    db.log(f"Study pack ready: {name}")

def next_task():
    done = {t["id"] for t in db.run("select id from tasks where status='done'")}
    for t in db.run("select * from tasks where status='pending' and run_after<=? order by id", (time.time(),)):
        if set(json.loads(t["deps"])) <= done:
            return t

def step():
    t = next_task()
    if not t:
        return False
    db.run("update tasks set status='running' where id=?", (t["id"],))
    try:
        do_extract() if t["kind"] == "extract" else do_lesson(t["concept"])
        db.run("update tasks set status='done', error=null where id=?", (t["id"],))
    except Exception as e:
        n = t["retries"] + 1
        status = "failed" if n >= MAX_RETRIES else "pending"
        db.run("update tasks set status=?, retries=?, run_after=?, error=? where id=?",
               (status, n, time.time() + 2 ** n, str(e), t["id"]))
        db.log(f"Task {t['id']} error: {e}. " + ("Needs your help." if status == "failed" else "Will retry."))
    return True

def submit_quiz(name, score):
    db.run("update concepts set mastery=? where name=?", (score, name))
    if score < PASS:
        db.run("update concepts set hours=min(hours+0.5, 6) where name=?", (name,))
        db.log(f"{name}: {score:.0%}. Added revision time and replanned.")
    else:
        db.log(f"{name}: {score:.0%}. Mastered.")
    plan()

def next_day():
    day = db.get("day")
    missed = [c["name"] for c in concepts()
              if not c["skipped"] and c["mastery"] < PASS and c["due"] <= day]
    db.put("day", day + 1)
    if missed:
        db.log("Missed: " + ", ".join(missed) + ". Rescheduled.")
    plan()
