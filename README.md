# python-ai

FastAPI backend managed with [uv](https://docs.astral.sh/uv/), plus a Flutter client under `client/`.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Flutter (for the `client/` app)

## Setup

```bash
git clone https://github.com/Ghon4/python-ai.git
cd python-ai
uv sync
```

## Run the API

```bash
uv run uvicorn python_ai.main:app --reload --host 0.0.0.0 --port 8000
```

`POST /chat` accepts `{ "message": "..." }` and returns `{ "reply": "...", "source": "mock" }`. Blank and oversized messages (over 2000 characters) are rejected with 422.

## Run checks

```bash
uv run pytest
```

## Flutter client

```bash
cd client
flutter pub get
flutter run
```

Android emulator reaches the host machine at `http://10.0.2.2:8000`. Desktop/Chrome can use `http://127.0.0.1:8000`.
