import '../../../data/chat_api.dart';
import '../domain/chat_models.dart';

export '../../../data/chat_api.dart' show ChatApiException;

/// Thin wrapper over [ChatApi] for the Chat feature.
class ChatRepository {
  ChatRepository({ChatApi? api}) : _api = api ?? ChatApi();

  final ChatApi _api;

  Stream<ChatStreamEvent> streamMessage(
    String message, {
    bool fail = false,
  }) => _api.streamMessage(message, fail: fail);
}
