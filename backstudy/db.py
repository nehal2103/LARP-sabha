import json, sqlite3, time

PATH = "tutor.db"
SCHEMA = """
create table if not exists meta(key text primary key, value text);
create table if not exists concepts(name text primary key, pos int, prereqs text, importance int,
  hours real, mastery real default 0, skipped int default 0, due int, lesson text, quiz text);
create table if not exists tasks(id integer primary key, kind text, concept text, deps text,
  status text default 'pending', retries int default 0, run_after real default 0, error text);
create table if not exists logs(id integer primary key, at text, message text);
"""

def run(sql, args=()):
    con = sqlite3.connect(PATH, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()

def init():
    con = sqlite3.connect(PATH)
    con.executescript(SCHEMA)
    con.close()

def get(key, default=None):
    rows = run("select value from meta where key=?", (key,))
    return json.loads(rows[0]["value"]) if rows else default

def put(key, value):
    run("insert or replace into meta values(?,?)", (key, json.dumps(value)))

def log(message):
    run("insert into logs(at,message) values(?,?)", (time.strftime("%H:%M:%S"), message))

def add_task(kind, concept=None, deps=()):
    run("insert into tasks(kind,concept,deps) values(?,?,?)", (kind, concept, json.dumps(list(deps))))

def reset():
    for table in ("meta", "concepts", "tasks", "logs"):
        run(f"delete from {table}")
