import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/features/agent/domain/agent_models.dart';

Map<String, Object?> json({Map<String, Object?> changes = const {}}) => {
      'id': 'p1',
      'status': 'pending',
      'action': 'create_github_issue',
      'repo': 'mghon/python-ai',
      'title': 'Mention the eval report',
      'body': 'The README does not link to the report.',
      'rationale': 'The goal asks for it.',
      'issue_url': null,
      'issue_number': null,
      'error': null,
      ...changes,
    };

void main() {
  group('AgentProposal.fromJson', () {
    test('reads a pending proposal', () {
      final proposal = AgentProposal.fromJson(json());

      expect(proposal.id, 'p1');
      expect(proposal.status, ProposalStatus.pending);
      expect(proposal.repo, 'mghon/python-ai');
      expect(proposal.title, 'Mention the eval report');
      expect(proposal.body, 'The README does not link to the report.');
      expect(proposal.rationale, 'The goal asks for it.');
      expect(proposal.issueUrl, isNull);
      expect(proposal.issueNumber, isNull);
      expect(proposal.error, isNull);
    });

    test('reads the issue link of an executed proposal', () {
      final proposal = AgentProposal.fromJson(json(changes: {
        'status': 'executed',
        'issue_url': 'https://github.com/mghon/python-ai/issues/9',
        'issue_number': 9,
      }));

      expect(proposal.status, ProposalStatus.executed);
      expect(proposal.issueUrl, 'https://github.com/mghon/python-ai/issues/9');
      expect(proposal.issueNumber, 9);
    });

    test('reads the error of a failed proposal', () {
      final proposal = AgentProposal.fromJson(json(changes: {
        'status': 'failed',
        'error': 'GitHub did not answer in time.',
      }));

      expect(proposal.status, ProposalStatus.failed);
      expect(proposal.error, 'GitHub did not answer in time.');
    });

    test('reads every status the server can send', () {
      for (final name in ['pending', 'approved', 'rejected', 'executed', 'failed']) {
        expect(AgentProposal.fromJson(json(changes: {'status': name})).status.name, name);
      }
    });

    for (final entry in {
      'an unknown status': {'status': 'auto-approved'},
      'a missing id': {'id': null},
      'a title that is not text': {'title': 5},
      'an issue number that is text': {'issue_number': 'nine'},
      'an error that is a number': {'error': 3},
    }.entries) {
      test('rejects ${entry.key}', () {
        expect(
          () => AgentProposal.fromJson(json(changes: entry.value)),
          throwsFormatException,
        );
      });
    }

    test('rejects a body that is not an object', () {
      expect(() => AgentProposal.fromJson([]), throwsFormatException);
    });
  });

  group('proposalsFromJson', () {
    test('reads the proposals list in order', () {
      final proposals = proposalsFromJson({
        'proposals': [json(), json(changes: {'id': 'p2'})],
      });

      expect(proposals.map((p) => p.id), ['p1', 'p2']);
    });

    test('reads an empty list', () {
      expect(proposalsFromJson({'proposals': []}), isEmpty);
    });

    test('rejects a response without a list', () {
      expect(() => proposalsFromJson({'proposals': 'none'}), throwsFormatException);
      expect(() => proposalsFromJson({}), throwsFormatException);
    });
  });
}
