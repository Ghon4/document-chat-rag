import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/data/chat_api.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';

import '../support/scripted_adapter.dart';

void main() {
  ChatApi apiWith(FetchHandler handler) {
    final dio = Dio(BaseOptions(baseUrl: 'http://example.test'));
    dio.httpClientAdapter = ScriptedAdapter(handler);
    return ChatApi(dio: dio, maxAttempts: 1);
  }

  group('ask', () {
    test('posts the request to /ask and parses the answer', () async {
      late RequestOptions seen;
      final api = apiWith((options) async {
        seen = options;
        return jsonResponse({
          'answer': 'A fixture provides test data.',
          'grounded': true,
          'sources': [
            {
              'source': 'pytest-fixtures.md',
              'chunk_index': 3,
              'distance': 0.31,
              'content': 'A fixture is a function that provides test data.',
            },
          ],
        });
      });

      final response = await api.ask(
        const AskRequest(question: 'What is a fixture?', user: 'alice', k: 3),
      );

      expect(seen.method, 'POST');
      expect(seen.path, '/ask');
      expect(seen.data, {
        'question': 'What is a fixture?',
        'user': 'alice',
        'k': 3,
      });
      expect(response.grounded, isTrue);
      expect(response.sources.single.chunkIndex, 3);
    });

    test('allows more time for the model than a plain call', () async {
      late RequestOptions seen;
      final api = apiWith((options) async {
        seen = options;
        return jsonResponse({'answer': 'a', 'sources': [], 'grounded': false});
      });

      await api.ask(const AskRequest(question: 'q', user: 'alice'));

      expect(seen.receiveTimeout, const Duration(seconds: 45));
    });

    test('maps a server error to the same message as chat', () async {
      final api = apiWith(
        (options) async => jsonResponse({'detail': 'down'}, status: 503),
      );

      expect(
        () => api.ask(const AskRequest(question: 'q', user: 'alice')),
        throwsA(
          isA<ChatApiException>()
              .having((e) => e.message, 'message', 'Server error (503).')
              .having((e) => e.retryable, 'retryable', isTrue),
        ),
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
        () => api.ask(const AskRequest(question: 'q', user: 'alice')),
        throwsA(
          isA<ChatApiException>().having(
            (e) => e.message,
            'message',
            contains('Could not connect'),
          ),
        ),
      );
    });

    test('reports a response of the wrong shape as an error', () async {
      final api = apiWith((options) async => jsonResponse({'answer': 'a'}));

      expect(
        () => api.ask(const AskRequest(question: 'q', user: 'alice')),
        throwsA(
          isA<ChatApiException>().having(
            (e) => e.message,
            'message',
            'Unexpected response shape from server.',
          ),
        ),
      );
    });
  });

  group('listDocuments', () {
    test('gets /documents for the user and parses the files', () async {
      late RequestOptions seen;
      final api = apiWith((options) async {
        seen = options;
        return jsonResponse({
          'documents': [
            {'source': 'notes.md', 'chunks': 3},
            {'source': 'uv-projects.md', 'chunks': 5},
          ],
        });
      });

      final documents = await api.listDocuments('alice');

      expect(seen.method, 'GET');
      expect(seen.path, '/documents');
      expect(seen.queryParameters, {'user': 'alice'});
      expect(documents.map((d) => d.source), ['notes.md', 'uv-projects.md']);
      expect(documents.map((d) => d.chunks), [3, 5]);
    });

    test('maps a server error and a bad shape to ChatApiException', () async {
      final failing = apiWith(
        (options) async => jsonResponse({'detail': 'down'}, status: 503),
      );
      final malformed = apiWith(
        (options) async => jsonResponse({'documents': 'none'}),
      );

      expect(
        () => failing.listDocuments('alice'),
        throwsA(
          isA<ChatApiException>().having(
            (e) => e.message,
            'message',
            'Server error (503).',
          ),
        ),
      );
      expect(
        () => malformed.listDocuments('alice'),
        throwsA(
          isA<ChatApiException>().having(
            (e) => e.message,
            'message',
            'Unexpected response shape from server.',
          ),
        ),
      );
    });
  });
}
