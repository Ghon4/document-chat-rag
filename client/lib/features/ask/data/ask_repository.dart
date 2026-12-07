import '../../../data/chat_api.dart';
import '../domain/ask_models.dart';

export '../../../data/chat_api.dart' show ChatApiException;

/// Thin wrapper over [ChatApi] for the Ask feature.
class AskRepository {
  AskRepository({ChatApi? api}) : _api = api ?? ChatApi();

  final ChatApi _api;

  Future<AskResponse> ask(AskRequest request) => _api.ask(request);

  Stream<AskStreamEvent> stream(AskRequest request) => _api.streamAsk(request);

  Future<AskVoiceResponse> voice(AskVoiceRequest request) =>
      _api.askVoice(request);
}
