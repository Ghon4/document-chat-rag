import '../../../data/chat_api.dart';
import '../domain/agent_models.dart';

export '../../../data/chat_api.dart' show ChatApiException;

/// Thin wrapper over [ChatApi] for the approvals feature.
class AgentRepository {
  AgentRepository({ChatApi? api}) : _api = api ?? ChatApi();

  final ChatApi _api;

  Future<List<AgentProposal>> listProposals(String user) =>
      _api.listProposals(user);

  Future<AgentProposal> propose(String goal, String user) =>
      _api.proposeProposal(goal, user);

  /// Approving is what makes the server create the issue, once.
  Future<AgentProposal> approve(String id, String user) =>
      _api.approveProposal(id, user);

  Future<AgentProposal> reject(String id, String user) =>
      _api.rejectProposal(id, user);
}
