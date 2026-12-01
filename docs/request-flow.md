# POST /chat request flow

1. ChatScreen calls ChatApi.sendMessage (client/lib/chat_screen.dart).
2. ChatApi._sendOnce posts {"message": "..."} to /chat with Dio. The base URL comes from client/lib/config.dart (10.0.2.2:8000 on the Android emulator).
3. CORSMiddleware in src/python_ai/main.py runs first. It answers browser preflight requests. A native app does not need it, a web build does.
4. FastAPI routes POST /chat to chat() in main.py.
5. The body is parsed into ChatRequest (src/python_ai/schemas.py). Max 2000 characters, blank messages are rejected, surrounding whitespace is stripped. A bad body returns 422 before chat() runs.
6. If ?fail=true, chat() raises a 500.
7. Otherwise chat() calls build_mock_reply (src/python_ai/chat.py) and returns ChatResponse.
8. FastAPI serializes it to {"reply": "...", "source": "mock"}, and Dio turns it into a ChatResult.
9. ChatApi retries once on connection errors, timeouts and 5xx. It does not retry a 422.