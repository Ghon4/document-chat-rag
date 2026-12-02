import 'package:python_ai_client/data/chat_api.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';

/// A ChatApi whose /ask and /documents calls are answered by the test.
class FakeApi extends ChatApi {
  FakeApi({this.onAsk, this.onList});

  Future<AskResponse> Function(AskRequest request)? onAsk;
  Future<List<DocumentInfo>> Function(String user)? onList;

  final List<AskRequest> asked = [];
  final List<String> listed = [];

  @override
  Future<AskResponse> ask(AskRequest request) {
    asked.add(request);
    return onAsk!(request);
  }

  @override
  Future<List<DocumentInfo>> listDocuments(String user) {
    listed.add(user);
    return onList!(user);
  }
}

const fixtureCitation = Citation(
  source: 'pytest-fixtures.md',
  chunkIndex: 3,
  distance: 0.31,
  content: 'A fixture is a function that provides test data.',
);

const conftestCitation = Citation(
  source: 'pytest-fixtures.md',
  chunkIndex: 4,
  distance: 0.42,
  content: 'Fixtures can be shared through conftest.py.',
);

const groundedAnswer = AskResponse(
  answer: 'A fixture provides test data.',
  sources: [fixtureCitation, conftestCitation],
  grounded: true,
);

const refusal = AskResponse(
  answer: 'I do not have that in the ingested documents.',
  sources: [],
  grounded: false,
);
