# python_ai_client

Flutter client for the local `python-ai` mock chat API.

## What it does

- Posts `{ "message": "..." }` to `POST /chat` with [`dio`](https://pub.dev/packages/dio)
- Shows loading, success, and handled error states
- Optionally sends `?fail=true` to practice simulated server failures
- Retries once automatically on connection / 5xx errors, and exposes a Retry button in the UI

## Base URL

| Target | Base URL |
| --- | --- |
| Android emulator | `http://10.0.2.2:8000` |
| Desktop / Chrome / iOS simulator | `http://127.0.0.1:8000` |

Override at run time:

```bash
flutter run --dart-define=API_BASE_URL=http://192.168.1.10:8000
```

## Run

Start the API from the repo root, then:

```bash
flutter pub get
flutter run
```

## Tests

```bash
flutter test
```

Chat API tests use a mocked Dio adapter and do not require the backend to be running.
