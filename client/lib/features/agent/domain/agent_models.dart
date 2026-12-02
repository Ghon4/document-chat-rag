/// Types for the approvals screen: the proposals the agent drafted and where
/// each one stands.
///
/// `fromJson` checks every field and throws a [FormatException] when the
/// server sends something else, so a bad response becomes an error state
/// instead of a crash further down.
library;

/// Where a proposal stands.
///
/// pending: waiting for a person. approved: a person approved it and the one
/// GitHub call is under way. executed: the issue exists. rejected: a person
/// said no and nothing was sent. failed: the GitHub call did not work and the
/// proposal can be approved again.
enum ProposalStatus { pending, approved, rejected, executed, failed }

/// One proposal: a GitHub issue the agent wants to create, waiting for a
/// person to approve or reject it.
class AgentProposal {
  const AgentProposal({
    required this.id,
    required this.status,
    required this.repo,
    required this.title,
    required this.body,
    required this.rationale,
    this.issueUrl,
    this.issueNumber,
    this.error,
  });

  factory AgentProposal.fromJson(Object? json) {
    final map = _asMap(json, 'proposal');
    return AgentProposal(
      id: _string(map, 'id'),
      status: _status(map),
      repo: _string(map, 'repo'),
      title: _string(map, 'title'),
      body: _string(map, 'body'),
      rationale: _string(map, 'rationale'),
      issueUrl: _optionalString(map, 'issue_url'),
      issueNumber: _optionalInt(map, 'issue_number'),
      error: _optionalString(map, 'error'),
    );
  }

  final String id;
  final ProposalStatus status;
  final String repo;
  final String title;
  final String body;

  /// Why the agent proposed it.
  final String rationale;

  /// Set once the issue exists.
  final String? issueUrl;
  final int? issueNumber;

  /// Why the last attempt failed. A fixed message from the server.
  final String? error;
}

/// Reads the body of GET /agent/proposals.
List<AgentProposal> proposalsFromJson(Object? json) {
  final proposals = _asMap(json, 'response')['proposals'];
  if (proposals is! List) {
    throw const FormatException('proposals is not a list.');
  }
  return proposals.map(AgentProposal.fromJson).toList();
}

Map<String, Object?> _asMap(Object? json, String what) {
  if (json is! Map<String, Object?>) {
    throw FormatException('The $what is not an object.');
  }
  return json;
}

String _string(Map<String, Object?> map, String key) {
  final value = map[key];
  if (value is! String) throw FormatException('$key is not a string.');
  return value;
}

String? _optionalString(Map<String, Object?> map, String key) {
  final value = map[key];
  if (value == null) return null;
  if (value is! String) throw FormatException('$key is not a string.');
  return value;
}

int? _optionalInt(Map<String, Object?> map, String key) {
  final value = map[key];
  if (value == null) return null;
  if (value is! int) throw FormatException('$key is not an integer.');
  return value;
}

ProposalStatus _status(Map<String, Object?> map) {
  final name = _string(map, 'status');
  for (final status in ProposalStatus.values) {
    if (status.name == name) return status;
  }
  throw FormatException('status "$name" is not known.');
}
