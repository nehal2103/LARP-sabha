import json
import streamlit as st
from pypdf import PdfReader
import agent, db, llm

db.init()
st.set_page_config(page_title="Paper prep tutor", layout="wide")
st.title("Paper prep tutor")
if llm.mock_mode():
    st.info("Mock mode: sample concepts and quizzes. Set up .env for real content.")

with st.sidebar:
    pdf = st.file_uploader("Paper (PDF)", type="pdf")
    text = st.text_area("Or paste the abstract or text")
    days = st.number_input("Days until deadline", 1, 60, 7)
    hpd = st.number_input("Study hours per day", 0.5, 12.0, 2.0, 0.5)
    if st.button("Start", type="primary"):
        if pdf:
            text = "\n".join(p.extract_text() or "" for p in PdfReader(pdf).pages)
        if text.strip() or llm.mock_mode():
            agent.start(text, days, hpd)
        else:
            st.error("Upload a PDF with selectable text, or paste the text.")
    st.divider()
    if st.button("Fail the next AI call"):
        db.put("fail_next", True)
    if db.get("deadline") is not None:
        if st.button("Advance one day"):
            agent.next_day()
        new = st.number_input("Change deadline (day)", 1, 60, db.get("deadline"))
        if new != db.get("deadline"):
            db.put("deadline", new)
            db.log(f"Deadline moved to day {new}.")
            agent.plan()

@st.fragment(run_every=2)
def status():
    cs = agent.concepts()
    tasks = db.run("select * from tasks")
    if not tasks:
        st.write("Add a paper and press Start. Keep worker.py running.")
        return
    done = sum(t["status"] == "done" for t in tasks)
    ready = sum(c["mastery"] >= agent.PASS for c in cs)
    st.write(f"Day {db.get('day')} of {db.get('deadline')}. "
             f"Agent tasks done: {done}/{len(tasks)}. Concepts mastered: {ready}/{len(cs)}.")
    if db.get("short"):
        st.warning(f"Short by {db.get('short'):.1f} hours.")
    if db.get("proposal"):
        if st.button(f"Approve skipping {db.get('proposal')}"):
            agent.approve_skip()
    for t in tasks:
        if t["status"] == "failed":
            st.error(f"Task {t['id']} failed: {t['error']}")
            if st.button("Retry", key=f"retry{t['id']}"):
                db.run("update tasks set status='pending', retries=0 where id=?", (t["id"],))
    if cs:
        dot = "digraph{rankdir=LR; node[shape=box,style=filled];"
        for c in cs:
            color = "gray" if c["skipped"] else "palegreen" if c["mastery"] >= agent.PASS else "khaki"
            dot += f'{json.dumps(c["name"])}[fillcolor={color}];'
            dot += "".join(f'{json.dumps(p)}->{json.dumps(c["name"])};' for p in c["prereqs"])
        st.graphviz_chart(dot + "}")
        st.dataframe([{"Concept": c["name"], "Due day": c["due"], "Hours": c["hours"],
                       "Score": f"{c['mastery']:.0%}", "Skipped": bool(c["skipped"])} for c in cs])
    st.subheader("Agent activity")
    for row in db.run("select * from logs order by id desc limit 10"):
        st.text(f"{row['at']}  {row['message']}")

status()

ready = [c for c in agent.concepts() if c["quiz"] and not c["skipped"]]
if ready:
    st.subheader("Study")
    c = st.selectbox("Concept", ready, format_func=lambda c: c["name"])
    st.write(c["lesson"])
    quiz = json.loads(c["quiz"])
    picks = [st.radio(q["q"], range(len(q["options"])), index=None,
                      format_func=lambda i, q=q: q["options"][i], key=f"{c['name']}{n}")
             for n, q in enumerate(quiz)]
    if st.button("Submit answers"):
        score = sum(p == q["answer"] for p, q in zip(picks, quiz)) / len(quiz)
        agent.submit_quiz(c["name"], score)
        st.success(f"You scored {score:.0%}.")
