import 'package:python_ai_client/data/chat_api.dart';
import 'package:python_ai_client/features/agent/domain/agent_models.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';

/// A ChatApi whose /ask, /ask/stream, /documents and agent calls are answered
/// by the test.
class FakeApi extends ChatApi {
  FakeApi({
    this.onAsk,
    this.onVoice,
    this.onAskStream,
    this.onList,
    this.onProposals,
    this.onPropose,
    this.onApprove,
    this.onReject,
  });

  Future<AskResponse> Function(AskRequest request)? onAsk;

  /// Answers /ask/voice. A test that does not record never sets it.
  Future<AskVoiceResponse> Function(AskVoiceRequest request)? onVoice;

  /// Answers /ask/stream with the given events. When it is not set, [onAsk]
  /// answers instead and is played back as the events the server would send.
  Stream<AskStreamEvent> Function(AskRequest request)? onAskStream;
  Future<List<DocumentInfo>> Function(String user)? onList;
  Future<List<AgentProposal>> Function(String user)? onProposals;
  Future<AgentProposal> Function(String goal, String user)? onPropose;
  Future<AgentProposal> Function(String id, String user)? onApprove;
  Future<AgentProposal> Function(String id, String user)? onReject;

  final List<AskRequest> asked = [];
  final List<AskVoiceRequest> voiced = [];
  final List<String> listed = [];
  final List<String> proposalsListed = [];
  final List<String> proposed = [];
  final List<String> approved = [];
  final List<String> rejected = [];

  @override
  Future<AskResponse> ask(AskRequest request) {
    asked.add(request);
    return onAsk!(request);
  }

  @override
  Future<AskVoiceResponse> askVoice(AskVoiceRequest request) {
    voiced.add(request);
    return onVoice!(request);
  }

  @override
  Stream<AskStreamEvent> streamAsk(AskRequest request) async* {
    asked.add(request);
    final stream = onAskStream;
    if (stream != null) {
      yield* stream(request);
      return;
    }
    try {
      final response = await onAsk!(request);
      if (response.grounded) {
        yield AskStreamDelta(response.answer);
        yield AskStreamSources(response.sources);
      } else {
        yield AskStreamRefusal(response.answer);
      }
      yield const AskStreamDone();
    } on ChatApiException catch (error) {
      yield AskStreamError(error.message);
    }
  }

  @override
  Future<List<DocumentInfo>> listDocuments(String user) {
    listed.add(user);
    return onList!(user);
  }

  @override
  Future<List<AgentProposal>> listProposals(String user) {
    proposalsListed.add(user);
    return onProposals!(user);
  }

  @override
  Future<AgentProposal> proposeProposal(String goal, String user) {
    proposed.add(goal);
    return onPropose!(goal, user);
  }

  @override
  Future<AgentProposal> approveProposal(String id, String user) {
    approved.add(id);
    return onApprove!(id, user);
  }

  @override
  Future<AgentProposal> rejectProposal(String id, String user) {
    rejected.add(id);
    return onReject!(id, user);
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

const issueUrl = 'https://github.com/mghon/python-ai/issues/9';

const pendingProposal = AgentProposal(
  id: 'p1',
  status: ProposalStatus.pending,
  repo: 'mghon/python-ai',
  title: 'Mention the eval report in the README',
  body: 'The README does not say where the eval report is.',
  rationale: 'The goal asks for the README to mention the report.',
);

const executedProposal = AgentProposal(
  id: 'p1',
  status: ProposalStatus.executed,
  repo: 'mghon/python-ai',
  title: 'Mention the eval report in the README',
  body: 'The README does not say where the eval report is.',
  rationale: 'The goal asks for the README to mention the report.',
  issueUrl: issueUrl,
  issueNumber: 9,
);

const rejectedProposal = AgentProposal(
  id: 'p1',
  status: ProposalStatus.rejected,
  repo: 'mghon/python-ai',
  title: 'Mention the eval report in the README',
  body: 'The README does not say where the eval report is.',
  rationale: 'The goal asks for the README to mention the report.',
);

const failedProposal = AgentProposal(
  id: 'p1',
  status: ProposalStatus.failed,
  repo: 'mghon/python-ai',
  title: 'Mention the eval report in the README',
  body: 'The README does not say where the eval report is.',
  rationale: 'The goal asks for the README to mention the report.',
  error: 'GitHub did not answer in time. Check the repository before retrying.',
);
