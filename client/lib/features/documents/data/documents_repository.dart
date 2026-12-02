import '../../../data/chat_api.dart';
import '../../ask/domain/ask_models.dart';

export '../../../data/chat_api.dart' show ChatApiException;

/// Thin wrapper over [ChatApi] for the Documents feature.
class DocumentsRepository {
  DocumentsRepository({ChatApi? api}) : _api = api ?? ChatApi();

  final ChatApi _api;

  Future<List<DocumentInfo>> listDocuments(String user) =>
      _api.listDocuments(user);
}
