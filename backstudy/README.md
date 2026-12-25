# Paper prep tutor (PS09 starter)

## Install (Python 3.10+)
    python -m venv .venv
    source .venv/bin/activate      # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    cp .env.example .env           # Windows: copy .env.example .env

## Run (two terminals, both in this folder with the venv active)
    python worker.py
    streamlit run app.py

It starts in mock mode. For real content, fill LLM_BASE_URL, LLM_API_KEY and LLM_MODEL in .env,
using values from your provider, then restart both.

## Demo
1. Press Start and watch study packs appear.
2. Stop the worker (Ctrl+C) midway, start it again: it continues.
3. Press "Fail the next AI call" before Start or during the run: it retries.
4. Fail a quiz, advance a day, shorten the deadline, approve a skip.

## Not built yet
Source search, checking lessons against sources, final readiness report, metrics screen.

Use one worker and one user. Pressing Start clears the previous objective.
