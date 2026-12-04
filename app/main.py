from fastapi import FastAPI

app = FastAPI(title="LeadPilot")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
