import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/data/chat_api.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';

import '../support/scripted_adapter.dart';

const _request = AskRequest(question: 'What is a fixture?', user: 'alice');

void main() {
  group('ChatApi.streamAsk', () {
    test('deltas, then sources, then done', () async {
      final api = _apiReturning([
        _event({'type': 'delta', 'text': 'A fixture '}),
        _event({'type': 'delta', 'text': 'provides data.'}),
        _event({
          'type': 'sources',
          'sources': [_citation(3), _citation(4)],
        }),
        _event({'type': 'done', 'source': 'llm'}),
      ]);

      final events = await api.streamAsk(_request).toList();

      expect(events, hasLength(4));
      expect(
        events.whereType<AskStreamDelta>().map((e) => e.text).join(),
        'A fixture provides data.',
      );
      final sources = events[2] as AskStreamSources;
      expect(sources.sources.map((c) => c.chunkIndex), [3, 4]);
      expect(sources.sources.first.source, 'pytest-fixtures.md');
      expect(events.last, isA<AskStreamDone>());
    });

    test('opens a streamed POST to /ask/stream with the question', () async {
      late RequestOptions seen;
      final api = _api((options) async {
        seen = options;
        return _body([
          _event({'type': 'done', 'source': 'llm'}),
        ]);
      });

      await api.streamAsk(_request).toList();

      expect(seen.method, 'POST');
      expect(seen.path, '/ask/stream');
      expect(seen.data, {'question': 'What is a fixture?', 'user': 'alice'});
      expect(seen.responseType, ResponseType.stream);
    });

    test('a refusal on its own ends the stream cleanly', () async {
      final api = _apiReturning([
        _event({'type': 'refusal', 'answer': 'Not in the documents.'}),
      ]);

      final events = await api.streamAsk(_request).toList();

      expect(events, hasLength(2));
      expect((events.first as AskStreamRefusal).answer, 'Not in the documents.');
      expect(events.last, isA<AskStreamDone>());
    });

    test('a refusal after deltas comes through in order', () async {
      final api = _apiReturning([
        _event({'type': 'delta', 'text': 'Not in '}),
        _event({'type': 'refusal', 'answer': 'Not in the documents.'}),
        _event({'type': 'done', 'source': 'llm'}),
      ]);

      final events = await api.streamAsk(_request).toList();

      expect(events.map((e) => e.runtimeType).toList(), [
        AskStreamDelta,
        AskStreamRefusal,
        AskStreamDone,
      ]);
    });

    test('an error event is the last event', () async {
      final api = _apiReturning([
        _event({'type': 'delta', 'text': 'A fix'}),
        _event({
          'type': 'error',
          'message': 'The language model is rate limited right now. Try again soon.',
        }),
      ]);

      final events = await api.streamAsk(_request).toList();

      expect(events.last, isA<AskStreamError>());
      expect(
        (events.last as AskStreamError).message,
        'The language model is rate limited right now. Try again soon.',
      );
    });

    test('a stream that closes before the end is an error', () async {
      final api = _apiReturning([
        _event({'type': 'delta', 'text': 'A fix'}),
      ]);

      final events = await api.streamAsk(_request).toList();

      expect(events.last, isA<AskStreamError>());
    });

    test('an event split across two chunks is parsed once', () async {
      final bytes = utf8.encode(
        _event({'type': 'delta', 'text': 'Hello'}) +
            _event({'type': 'done', 'source': 'llm'}),
      );
      final cut = utf8.encode('data: {"type":"del').length;
      final api = _api(
        (options) async => ResponseBody(
          Stream.fromIterable([
            Uint8List.fromList(bytes.sublist(0, cut)),
            Uint8List.fromList(bytes.sublist(cut)),
          ]),
          200,
        ),
      );

      final events = await api.streamAsk(_request).toList();

      expect(events, hasLength(2));
      expect((events.first as AskStreamDelta).text, 'Hello');
    });

    test('an unknown event type is skipped', () async {
      final api = _apiReturning([
        _event({'type': 'ping'}),
        _event({'type': 'done', 'source': 'llm'}),
      ]);

      final events = await api.streamAsk(_request).toList();

      expect(events, hasLength(1));
      expect(events.single, isA<AskStreamDone>());
    });

    test('malformed sources become an error event', () async {
      final api = _apiReturning([
        _event({'type': 'sources', 'sources': 'nope'}),
      ]);

      final events = await api.streamAsk(_request).toList();

      expect(events.single, isA<AskStreamError>());
    });

    test('a 429 is a readable rate limit line, not a status code', () async {
      final api = _api((options) async {
        return jsonResponse({
          'detail': 'The language model is rate limited right now. Try again soon.',
        }, status: 429);
      });

      final events = await api.streamAsk(_request).toList();

      expect(events, hasLength(1));
      final message = (events.single as AskStreamError).message;
      expect(message, contains('rate limited'));
      expect(message, isNot(contains('429')));
    });

    test('another HTTP error keeps the status in the message', () async {
      final api = _api((options) async {
        return jsonResponse({'detail': 'down'}, status: 503);
      });

      final events = await api.streamAsk(_request).toList();

      expect((events.single as AskStreamError).message, 'Server error (503).');
    });

    test('a connection failure becomes an error event', () async {
      final api = _api((options) async {
        throw DioException(
          requestOptions: options,
          type: DioExceptionType.connectionError,
        );
      });

      final events = await api.streamAsk(_request).toList();

      expect(
        (events.single as AskStreamError).message,
        contains('Could not connect'),
      );
    });
  });

  group('ChatApi.ask', () {
    test('a 429 is a readable rate limit line', () async {
      final api = _api((options) async {
        return jsonResponse({'detail': 'slow down'}, status: 429);
      });

      await expectLater(
        api.ask(_request),
        throwsA(
          isA<ChatApiException>().having(
            (e) => e.message,
            'message',
            contains('rate limited'),
          ),
        ),
      );
    });
  });
}

Map<String, Object?> _citation(int index) => {
      'source': 'pytest-fixtures.md',
      'chunk_index': index,
      'distance': 0.2,
      'content': 'Chunk $index text.',
    };

String _event(Map<String, Object?> json) => 'data: ${jsonEncode(json)}\n\n';

ResponseBody _body(List<String> chunks) {
  return ResponseBody(
    Stream.fromIterable(chunks.map((c) => Uint8List.fromList(utf8.encode(c)))),
    200,
    headers: {
      Headers.contentTypeHeader: ['text/event-stream'],
    },
  );
}

ChatApi _apiReturning(List<String> chunks) =>
    _api((options) async => _body(chunks));

ChatApi _api(Future<ResponseBody> Function(RequestOptions options) handler) {
  final dio = Dio(BaseOptions(baseUrl: 'http://example.test'));
  dio.httpClientAdapter = ScriptedAdapter(handler);
  return ChatApi(dio: dio, maxAttempts: 1);
}
