from fastapi import FastAPI

app = FastAPI(title="AdaType API")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
