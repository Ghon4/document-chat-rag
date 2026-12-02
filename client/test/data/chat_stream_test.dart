import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/data/chat_api.dart';
import 'package:python_ai_client/features/chat/domain/chat_models.dart';

void main() {
  group('ChatApi.streamMessage', () {
    test('deltas arrive in order and build the full reply', () async {
      final api = _apiReturning([
        _event({'type': 'delta', 'text': 'Hel'}),
        _event({'type': 'delta', 'text': 'lo '}),
        _event({'type': 'delta', 'text': 'world'}),
        _event({'type': 'done', 'source': 'llm'}),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(events, hasLength(4));
      expect(events[0], isA<ChatStreamDelta>());
      expect(_text(events), 'Hello world');
      expect(
        events.whereType<ChatStreamDelta>().map((e) => e.text).toList(),
        ['Hel', 'lo ', 'world'],
      );
      expect(events.last, isA<ChatStreamDone>());
      expect((events.last as ChatStreamDone).source, 'llm');
    });

    test('opens a streamed POST to /chat/stream with the message', () async {
      late RequestOptions seen;
      final api = _api((options) async {
        seen = options;
        return _body([
          _event({'type': 'done', 'source': 'llm'}),
        ]);
      });

      await api.streamMessage('hello there', fail: true).toList();

      expect(seen.method, 'POST');
      expect(seen.path, '/chat/stream');
      expect(seen.data, {'message': 'hello there'});
      expect(seen.responseType, ResponseType.stream);
      expect(seen.queryParameters['fail'], 'true');
    });

    test('an event split across two chunks is parsed once', () async {
      final bytes = utf8.encode(
        _event({'type': 'delta', 'text': 'Hello'}) +
            _event({'type': 'done', 'source': 'llm'}),
      );
      final cut = utf8.encode('data: {"type":"del').length;
      final api = _apiReturningChunks([
        bytes.sublist(0, cut),
        bytes.sublist(cut),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(events, hasLength(2));
      expect(_text(events), 'Hello');
      expect(events.last, isA<ChatStreamDone>());
    });

    test('a blank line split across chunks still ends the event', () async {
      final api = _apiReturningChunks([
        utf8.encode('data: {"type":"delta","text":"A"}\n'),
        utf8.encode('\ndata: {"type":"done","source":"llm"}\n'),
        utf8.encode('\n'),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(_text(events), 'A');
      expect(events.last, isA<ChatStreamDone>());
    });

    test('several events in one chunk are all delivered', () async {
      final api = _apiReturning([
        _event({'type': 'delta', 'text': 'a'}) +
            _event({'type': 'delta', 'text': 'b'}) +
            _event({'type': 'done', 'source': 'llm'}),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(_text(events), 'ab');
      expect(events.last, isA<ChatStreamDone>());
    });

    test('a multi-byte character split across chunks is decoded', () async {
      const reply = 'héllo ✓ 😀';
      final bytes = utf8.encode(
        _event({'type': 'delta', 'text': reply}) +
            _event({'type': 'done', 'source': 'llm'}),
      );

      for (var cut = 1; cut < bytes.length; cut++) {
        final api = _apiReturningChunks([
          bytes.sublist(0, cut),
          bytes.sublist(cut),
        ]);

        final events = await api.streamMessage('hi').toList();

        expect(_text(events), reply, reason: 'cut at byte $cut');
        expect(events.last, isA<ChatStreamDone>(), reason: 'cut at byte $cut');
      }
    });

    test('one byte at a time works too', () async {
      final bytes = utf8.encode(
        _event({'type': 'delta', 'text': 'né'}) +
            _event({'type': 'done', 'source': 'llm'}),
      );
      final api = _apiReturningChunks([
        for (final byte in bytes) [byte],
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(_text(events), 'né');
      expect(events.last, isA<ChatStreamDone>());
    });

    test('CRLF line endings are accepted', () async {
      final api = _apiReturningChunks([
        utf8.encode('data: {"type":"delta","text":"A"}\r\n\r\n'),
        utf8.encode('data: {"type":"done","source":"llm"}\r\n\r\n'),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(_text(events), 'A');
      expect(events.last, isA<ChatStreamDone>());
    });

    test('an error event is delivered and ends the stream', () async {
      final api = _apiReturning([
        _event({'type': 'delta', 'text': 'Hel'}),
        _event({'type': 'error', 'message': 'The model dropped the stream.'}),
        _event({'type': 'delta', 'text': 'ignored'}),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(events, hasLength(2));
      expect(events.last, isA<ChatStreamError>());
      expect(
        (events.last as ChatStreamError).message,
        'The model dropped the stream.',
      );
    });

    test('nothing after done is delivered', () async {
      final api = _apiReturning([
        _event({'type': 'delta', 'text': 'A'}),
        _event({'type': 'done', 'source': 'llm'}),
        _event({'type': 'delta', 'text': 'late'}),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(_text(events), 'A');
      expect(events.last, isA<ChatStreamDone>());
    });

    test('a stream that closes without done is an error', () async {
      final api = _apiReturning([
        _event({'type': 'delta', 'text': 'Hel'}),
        _event({'type': 'delta', 'text': 'lo'}),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(_text(events), 'Hello');
      expect(events.last, isA<ChatStreamError>());
      expect(events.whereType<ChatStreamDone>(), isEmpty);
    });

    test('an empty stream is an error', () async {
      final api = _apiReturning(const []);

      final events = await api.streamMessage('hi').toList();

      expect(events, hasLength(1));
      expect(events.single, isA<ChatStreamError>());
    });

    test('a stream cut off in the middle of an event is an error', () async {
      final api = _apiReturningChunks([
        utf8.encode(_event({'type': 'delta', 'text': 'Hel'})),
        utf8.encode('data: {"type":"done","sou'),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(events.last, isA<ChatStreamError>());
      expect(events.whereType<ChatStreamDone>(), isEmpty);
    });

    test('a data line that is not valid JSON is an error', () async {
      final api = _apiReturning([
        _event({'type': 'delta', 'text': 'A'}),
        'data: not json\n\n',
        _event({'type': 'done', 'source': 'llm'}),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(events.last, isA<ChatStreamError>());
      expect(events.whereType<ChatStreamDone>(), isEmpty);
    });

    test('comment lines and unknown event types are ignored', () async {
      final api = _apiReturning([
        ': keep-alive\n\n',
        _event({'type': 'ping'}),
        _event({'type': 'delta', 'text': 'A'}),
        _event({'type': 'done', 'source': 'llm'}),
      ]);

      final events = await api.streamMessage('hi').toList();

      expect(_text(events), 'A');
      expect(events.last, isA<ChatStreamDone>());
    });

    test('an HTTP error status becomes an error event', () async {
      final api = _api((options) async {
        return ResponseBody.fromString(
          jsonEncode({'detail': 'The language model is not configured.'}),
          503,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType],
          },
        );
      });

      final events = await api.streamMessage('hi').toList();

      expect(events, hasLength(1));
      expect((events.single as ChatStreamError).message, 'Server error (503).');
    });

    test('a connection failure becomes an error event', () async {
      final api = _api((options) async {
        throw DioException(
          requestOptions: options,
          type: DioExceptionType.connectionError,
        );
      });

      final events = await api.streamMessage('hi').toList();

      expect(events, hasLength(1));
      expect(
        (events.single as ChatStreamError).message,
        contains('Could not connect'),
      );
    });

    test('a failure while reading the body becomes an error event', () async {
      final api = _api((options) async {
        Stream<Uint8List> body() async* {
          yield Uint8List.fromList(
            utf8.encode(_event({'type': 'delta', 'text': 'Hel'})),
          );
          throw const FormatException('connection reset');
        }

        return ResponseBody(body(), 200);
      });

      final events = await api.streamMessage('hi').toList();

      expect(_text(events), 'Hel');
      expect(events.last, isA<ChatStreamError>());
    });
  });
}

String _event(Map<String, Object?> json) => 'data: ${jsonEncode(json)}\n\n';

String _text(List<ChatStreamEvent> events) =>
    events.whereType<ChatStreamDelta>().map((e) => e.text).join();

ResponseBody _body(List<String> chunks) =>
    _bodyFromBytes(chunks.map(utf8.encode).toList());

ResponseBody _bodyFromBytes(List<List<int>> chunks) {
  return ResponseBody(
    Stream.fromIterable(chunks.map(Uint8List.fromList)),
    200,
    headers: {
      Headers.contentTypeHeader: ['text/event-stream'],
    },
  );
}

ChatApi _apiReturning(List<String> chunks) =>
    _api((options) async => _body(chunks));

ChatApi _apiReturningChunks(List<List<int>> chunks) =>
    _api((options) async => _bodyFromBytes(chunks));

ChatApi _api(Future<ResponseBody> Function(RequestOptions options) handler) {
  final dio = Dio(BaseOptions(baseUrl: 'http://example.test'));
  dio.httpClientAdapter = _ScriptedAdapter(handler);
  return ChatApi(dio: dio, maxAttempts: 1);
}

class _ScriptedAdapter implements HttpClientAdapter {
  _ScriptedAdapter(this._handler);

  final Future<ResponseBody> Function(RequestOptions options) _handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) {
    return _handler(options);
  }
}
