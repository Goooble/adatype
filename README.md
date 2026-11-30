# AdaType

AdaType is an accessibility-focused typing trainer for people with limited hand and finger motor control. The project aims to tailor practice and typing assistance to each person's abilities and measure progress against their own baseline.

This starter includes a React and TypeScript landing page and a FastAPI health endpoint. Adaptive exercises, personalized autocorrection, and keystroke collection are planned features.

## Run locally

Start the frontend with Node.js 22.12 or later.

```sh
cd frontend
npm ci
npm run dev
```

Open `http://localhost:5173`. Run `npm run build` to type-check the frontend and build it for production.

Start the API in a separate terminal with Python 3.11 or later.

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload --port 8000
```

Check `http://localhost:8000/health` for `{"status":"ok"}`. Open `http://localhost:8000/docs` to explore the API.
