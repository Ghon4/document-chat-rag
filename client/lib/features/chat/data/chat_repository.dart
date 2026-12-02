import '../../../data/chat_api.dart';

export '../../../data/chat_api.dart'
    show
        ChatApiException,
        ChatStreamDelta,
        ChatStreamDone,
        ChatStreamError,
        ChatStreamEvent;

/// Thin wrapper over [ChatApi] for the Chat feature.
class ChatRepository {
  ChatRepository({ChatApi? api}) : _api = api ?? ChatApi();

  final ChatApi _api;

  Stream<ChatStreamEvent> streamMessage(
    String message, {
    bool fail = false,
  }) => _api.streamMessage(message, fail: fail);
}
