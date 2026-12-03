import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/data/chat_api.dart';
import 'package:python_ai_client/features/agent/domain/agent_models.dart';

import '../support/scripted_adapter.dart';

Map<String, Object?> proposalJson({Map<String, Object?> changes = const {}}) => {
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
  ChatApi apiWith(FetchHandler handler) {
    final dio = Dio(BaseOptions(baseUrl: 'http://example.test'));
    dio.httpClientAdapter = ScriptedAdapter(handler);
    return ChatApi(dio: dio, maxAttempts: 1);
  }

  group('listProposals', () {
    test('gets /agent/proposals for the user and parses the list', () async {
      late RequestOptions seen;
      final api = apiWith((options) async {
        seen = options;
        return jsonResponse({
          'proposals': [proposalJson(), proposalJson(changes: {'id': 'p2'})],
        });
      });

      final proposals = await api.listProposals('alice');

      expect(seen.method, 'GET');
      expect(seen.path, '/agent/proposals');
      expect(seen.queryParameters, {'user': 'alice'});
      expect(proposals.map((p) => p.id), ['p1', 'p2']);
    });

    test('reports a response of the wrong shape as an error', () async {
      final api = apiWith((options) async => jsonResponse({'proposals': 3}));

      expect(
        () => api.listProposals('alice'),
        throwsA(isA<ChatApiException>().having(
          (e) => e.message,
          'message',
          'Unexpected response shape from server.',
        )),
      );
    });
  });

  group('approveProposal', () {
    test('posts the id and user to /agent/execute and parses the result', () async {
      late RequestOptions seen;
      final api = apiWith((options) async {
        seen = options;
        return jsonResponse(proposalJson(changes: {
          'status': 'executed',
          'issue_url': 'https://github.com/mghon/python-ai/issues/9',
          'issue_number': 9,
        }));
      });

      final proposal = await api.approveProposal('p1', 'alice');

      expect(seen.method, 'POST');
      expect(seen.path, '/agent/execute');
      expect(seen.data, {'proposal_id': 'p1', 'user': 'alice'});
      expect(proposal.status, ProposalStatus.executed);
      expect(proposal.issueUrl, 'https://github.com/mghon/python-ai/issues/9');
    });

    test('allows time for the call to GitHub', () async {
      late RequestOptions seen;
      final api = apiWith((options) async {
        seen = options;
        return jsonResponse(proposalJson());
      });

      await api.approveProposal('p1', 'alice');

      expect(seen.receiveTimeout, const Duration(seconds: 30));
    });

    test('shows the fixed message the server sends when GitHub fails', () async {
      final api = apiWith((options) async => jsonResponse(
            {'detail': 'GitHub rejected the token. Check GITHUB_TOKEN.'},
            status: 502,
          ));

      expect(
        () => api.approveProposal('p1', 'alice'),
        throwsA(isA<ChatApiException>()
            .having((e) => e.message, 'message',
                'GitHub rejected the token. Check GITHUB_TOKEN.')
            .having((e) => e.retryable, 'retryable', isTrue)),
      );
    });

    test('shows a conflict message and does not offer a retry', () async {
      final api = apiWith((options) async => jsonResponse(
            {'detail': 'This proposal was rejected.'},
            status: 409,
          ));

      expect(
        () => api.approveProposal('p1', 'alice'),
        throwsA(isA<ChatApiException>()
            .having((e) => e.message, 'message', 'This proposal was rejected.')
            .having((e) => e.retryable, 'retryable', isFalse)),
      );
    });

    test('falls back to the status code when there is no detail', () async {
      final api = apiWith((options) async => jsonResponse({'oops': 1}, status: 500));

      expect(
        () => api.approveProposal('p1', 'alice'),
        throwsA(isA<ChatApiException>()
            .having((e) => e.message, 'message', 'Server error (500).')),
      );
    });

    test('maps a refused connection to the could-not-connect message', () async {
      final api = apiWith((options) async {
        throw DioException(
          requestOptions: options,
          type: DioExceptionType.connectionError,
        );
      });

      expect(
        () => api.approveProposal('p1', 'alice'),
        throwsA(isA<ChatApiException>()
            .having((e) => e.message, 'message', contains('Could not connect'))),
      );
    });
  });

  group('rejectProposal', () {
    test('posts the id and user to /agent/reject', () async {
      late RequestOptions seen;
      final api = apiWith((options) async {
        seen = options;
        return jsonResponse(proposalJson(changes: {'status': 'rejected'}));
      });

      final proposal = await api.rejectProposal('p1', 'alice');

      expect(seen.method, 'POST');
      expect(seen.path, '/agent/reject');
      expect(seen.data, {'proposal_id': 'p1', 'user': 'alice'});
      expect(proposal.status, ProposalStatus.rejected);
    });
  });

  group('proposeProposal', () {
    test('posts the goal and user to /agent/propose and parses the result', () async {
      late RequestOptions seen;
      final api = apiWith((options) async {
        seen = options;
        return jsonResponse(proposalJson());
      });

      final proposal = await api.proposeProposal('Mention the eval report', 'alice');

      expect(seen.method, 'POST');
      expect(seen.path, '/agent/propose');
      expect(seen.data, {'goal': 'Mention the eval report', 'user': 'alice'});
      expect(seen.receiveTimeout, const Duration(seconds: 90));
      expect(proposal.id, 'p1');
      expect(proposal.status, ProposalStatus.pending);
    });

    test('surfaces a 403 refusal with its status code and no retry', () async {
      final api = apiWith((options) async => jsonResponse(
            {'detail': 'The proposed repo is not the configured repository.'},
            status: 403,
          ));

      expect(
        () => api.proposeProposal('Open an issue in other/repo', 'alice'),
        throwsA(isA<ChatApiException>()
            .having(
              (e) => e.message,
              'message',
              'The proposed repo is not the configured repository.',
            )
            .having((e) => e.statusCode, 'statusCode', 403)
            .having((e) => e.retryable, 'retryable', isFalse)),
      );
    });
  });
}
