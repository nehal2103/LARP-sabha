import json, os, re, requests
import db

def load_env():
    if os.path.exists(".env"):
        for line in open(".env"):
            if "=" in line and not line.startswith("#"):
                key, value = line.strip().split("=", 1)
                os.environ.setdefault(key, value)

load_env()

def mock_mode():
    return not os.getenv("LLM_API_KEY")

def ask_json(prompt):
    r = requests.post(
        os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions",
        headers={"Authorization": f"Bearer {os.environ['LLM_API_KEY']}"},
        json={"model": os.environ["LLM_MODEL"],
              "messages": [{"role": "user", "content": prompt + "\nReply with JSON only."}]},
        timeout=90)
    r.raise_for_status()
    text = r.json()["choices"][0]["message"]["content"]
    return json.loads(re.search(r"\{.*\}", text, re.S).group(0))

def maybe_fail():
    if db.get("fail_next"):
        db.put("fail_next", False)
        raise RuntimeError("Injected failure (demo)")

def extract(paper):
    maybe_fail()
    if mock_mode():  # fixed sample, ignores the uploaded paper
        rows = [("Vectors and matrices", [], 5, 2), ("Probability basics", [], 4, 2),
                ("Neural networks", ["Vectors and matrices"], 5, 3),
                ("Attention", ["Neural networks", "Probability basics"], 5, 3),
                ("Positional encoding", ["Vectors and matrices"], 2, 1),
                ("Transformer architecture", ["Attention"], 5, 3)]
        return [dict(zip(("name", "prereqs", "importance", "hours"), r)) for r in rows]
    return ask_json(
        "List 5 to 10 concepts a student must learn to understand this paper, prerequisites "
        'first. Format: {"concepts":[{"name":str,"prereqs":[earlier names],'
        '"importance":1-5,"hours":number}]}\n\nPAPER:\n' + paper[:12000])["concepts"]

def study_pack(concept, paper):
    maybe_fail()
    if mock_mode():
        quiz = [{"q": f"Sample question {i} on {concept} (mock: pick 'Right answer')",
                 "options": ["Wrong answer", "Right answer", "Another wrong one"], "answer": 1}
                for i in (1, 2, 3)]
        return {"lesson": f"Mock lesson for {concept}. Add an API key for real content.", "quiz": quiz}
    pack = ask_json(
        f"Teach '{concept}' to someone preparing to read the paper below. Give a lesson of about "
        '250 words and 3 multiple choice questions. Format: {"lesson":str,"quiz":[{"q":str,'
        '"options":[str,str,str],"answer":index}]}\n\nPAPER:\n' + paper[:6000])
    if not pack["quiz"] or any(q["answer"] not in range(len(q["options"])) for q in pack["quiz"]):
        raise ValueError("Invalid quiz from model")
    return pack
