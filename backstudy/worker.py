import time
import agent, db

db.init()
for t in db.run("select id from tasks where status='running'"):
    db.run("update tasks set status='pending' where id=?", (t["id"],))
    db.log(f"Resumed interrupted task {t['id']}.")

print("Worker running. Ctrl+C to stop.")
while True:
    worked = agent.step()
    time.sleep(1.5 if worked else 1)  # short pause so the demo is watchable
