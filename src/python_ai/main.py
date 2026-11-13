from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from python_ai.chat import build_mock_reply
from python_ai.schemas import ChatRequest, ChatResponse

app = FastAPI(title="python-ai", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/chat", response_model=ChatResponse)
def chat(
    body: ChatRequest,
    fail: bool = Query(False, description="When true, simulate a server failure"),
) -> ChatResponse:
    if fail:
        raise HTTPException(status_code=500, detail="Simulated server failure")
    return ChatResponse(reply=build_mock_reply(body.message), source="mock")


def main() -> None:
    import uvicorn

    uvicorn.run("python_ai.main:app", host="0.0.0.0", port=8000, reload=True)
