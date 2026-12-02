import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/data/chat_api.dart';

void main() {
  test('ChatApi returns mock reply from a mocked Dio response', () async {
    final dio = Dio(BaseOptions(baseUrl: 'http://example.test'));
    dio.httpClientAdapter = _ScriptedAdapter((options) async {
      expect(options.path, '/chat');
      expect(options.data, {'message': 'hello from flutter test'});
      return ResponseBody.fromString(
        jsonEncode({
          'reply': 'Mock reply: I received your message (22 characters).',
          'source': 'mock',
        }),
        200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType],
        },
      );
    });

    final api = ChatApi(dio: dio, maxAttempts: 1);
    final result = await api.sendMessage('hello from flutter test');

    expect(
      result.reply,
      'Mock reply: I received your message (22 characters).',
    );
    expect(result.source, 'mock');
  });

  test('ChatApi surfaces a handled connection error', () async {
    final dio = Dio(BaseOptions(baseUrl: 'http://example.test'));
    dio.httpClientAdapter = _ScriptedAdapter((options) async {
      throw DioException(
        requestOptions: options,
        type: DioExceptionType.connectionError,
        message: 'Connection failed',
      );
    });

    final api = ChatApi(dio: dio, maxAttempts: 1);

    expect(
      () => api.sendMessage('should fail'),
      throwsA(
        isA<ChatApiException>().having(
          (error) => error.message,
          'message',
          contains('Could not connect'),
        ),
      ),
    );
  });

  test('ChatApi retries once on a 500 response', () async {
    var calls = 0;
    final dio = Dio(BaseOptions(baseUrl: 'http://example.test'));
    dio.httpClientAdapter = _ScriptedAdapter((options) async {
      calls += 1;
      if (calls == 1) {
        return ResponseBody.fromString(
          jsonEncode({'detail': 'Simulated server failure'}),
          500,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType],
          },
        );
      }
      return ResponseBody.fromString(
        jsonEncode({'reply': 'recovered', 'source': 'mock'}),
        200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType],
        },
      );
    });

    final api = ChatApi(dio: dio, maxAttempts: 2);
    final result = await api.sendMessage('retry me');

    expect(calls, 2);
    expect(result.reply, 'recovered');
    expect(result.source, 'mock');
  });

  test('ChatApi sends fail=true query when requested', () async {
    final dio = Dio(BaseOptions(baseUrl: 'http://example.test'));
    dio.httpClientAdapter = _ScriptedAdapter((options) async {
      expect(options.queryParameters['fail'], 'true');
      return ResponseBody.fromString(
        jsonEncode({'detail': 'Simulated server failure'}),
        500,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType],
        },
      );
    });

    final api = ChatApi(dio: dio, maxAttempts: 1);

    expect(
      () => api.sendMessage('boom', fail: true),
      throwsA(
        isA<ChatApiException>().having(
          (error) => error.message,
          'message',
          'Server error (500).',
        ),
      ),
    );
  });
}

typedef _FetchHandler = Future<ResponseBody> Function(RequestOptions options);

class _ScriptedAdapter implements HttpClientAdapter {
  _ScriptedAdapter(this._handler);

  final _FetchHandler _handler;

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
