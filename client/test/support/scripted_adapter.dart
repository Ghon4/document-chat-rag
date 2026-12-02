import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';

typedef FetchHandler = Future<ResponseBody> Function(RequestOptions options);

/// A Dio adapter that answers from a function instead of the network.
class ScriptedAdapter implements HttpClientAdapter {
  ScriptedAdapter(this._handler);

  final FetchHandler _handler;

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

ResponseBody jsonResponse(Object body, {int status = 200}) {
  return ResponseBody.fromString(
    jsonEncode(body),
    status,
    headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
    },
  );
}
