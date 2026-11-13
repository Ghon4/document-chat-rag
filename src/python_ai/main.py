from fastapi import FastAPI

from python_ai.chat import build_mock_reply
from python_ai.schemas import ChatRequest, ChatResponse

app = FastAPI(title="python-ai", version="0.1.0")


@app.post("/chat", response_model=ChatResponse)
def chat(body: ChatRequest) -> ChatResponse:
    return ChatResponse(reply=build_mock_reply(body.message), source="mock")


def main() -> None:
    import uvicorn

    uvicorn.run("python_ai.main:app", host="0.0.0.0", port=8000, reload=True)
