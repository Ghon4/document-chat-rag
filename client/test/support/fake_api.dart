import 'package:python_ai_client/data/chat_api.dart';
import 'package:python_ai_client/features/agent/domain/agent_models.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';

/// A ChatApi whose /ask, /documents and agent calls are answered by the test.
class FakeApi extends ChatApi {
  FakeApi({
    this.onAsk,
    this.onList,
    this.onProposals,
    this.onPropose,
    this.onApprove,
    this.onReject,
  });

  Future<AskResponse> Function(AskRequest request)? onAsk;
  Future<List<DocumentInfo>> Function(String user)? onList;
  Future<List<AgentProposal>> Function(String user)? onProposals;
  Future<AgentProposal> Function(String goal, String user)? onPropose;
  Future<AgentProposal> Function(String id, String user)? onApprove;
  Future<AgentProposal> Function(String id, String user)? onReject;

  final List<AskRequest> asked = [];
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
