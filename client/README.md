# python_ai_client

Flutter client for the `document-chat-rag` backend (see the [root README](../README.md)).

## What it does

- **Ask**: the first screen. Sends a question to `POST /ask/stream`, shows the answer as it arrives, then tappable citations under it, or a separate card when the documents do not cover the question. A rate limit shows as a plain line.
- **Documents**: lists the stored files and their chunk counts from `GET /documents`.
- **Chat**: streams replies from `POST /chat/stream`, with a Retry button on errors. It is the last tab.
- Every screen shows loading, success and error states explicitly.
- All HTTP calls live in one class, `ChatApi` (built on [`dio`](https://pub.dev/packages/dio)), so tests can replace it with a fake.

## Base URL

| Target | Base URL |
| --- | --- |
| Android emulator | `http://10.0.2.2:8000` |
| Desktop / Chrome / iOS simulator | `http://127.0.0.1:8000` |

Override at run time:

```bash
flutter run --dart-define=API_BASE_URL=http://192.168.1.10:8000
```

Ask and Documents use the user name `public`. To use another, add `--dart-define=API_USER=alice`.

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

The tests use a mocked Dio adapter and a fake `ChatApi`, so they do not need the backend to be running.
