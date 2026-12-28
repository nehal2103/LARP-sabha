"""Swap a saved database into app-copy, with the app stopped: python load.py before-approval"""
import pathlib, sqlite3, sys
here = pathlib.Path(__file__).resolve().parent; live = here.parent / "app-copy" / "tutor.db"
def copy(a, b):
    x, y = sqlite3.connect(a), sqlite3.connect(b); x.backup(y); y.close(); x.close()
name = sys.argv[1]
if name != "finished": copy(live, here / "db" / "finished.db")
copy(here / "db" / f"{name}.db", live); print("loaded", name)
