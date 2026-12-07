import 'dart:convert';

import 'package:dio/dio.dart';

import '../core/config.dart';
import '../features/agent/domain/agent_models.dart';
import '../features/ask/domain/ask_models.dart';
import '../features/chat/domain/chat_models.dart';

class ChatApi {
  ChatApi({Dio? dio, String? baseUrl, this.maxAttempts = 2})
      : _dio = dio ??
            Dio(
              BaseOptions(
                baseUrl: baseUrl ?? apiBaseUrl,
                connectTimeout: const Duration(seconds: 5),
                receiveTimeout: const Duration(seconds: 10),
                headers: const {'Content-Type': 'application/json'},
              ),
            );

  final Dio _dio;
  final int maxAttempts;

  String get _baseUrl {
    final value = _dio.options.baseUrl;
    return value.isEmpty ? apiBaseUrl : value;
  }

  Future<ChatResult> sendMessage(
    String message, {
    bool fail = false,
  }) async {
    Object? lastError;

    for (var attempt = 1; attempt <= maxAttempts; attempt++) {
      try {
        return await _sendOnce(message, fail: fail);
      } on ChatApiException catch (error) {
        lastError = error;
        final canRetry = error.retryable && attempt < maxAttempts;
        if (!canRetry) {
          rethrow;
        }
      }
    }

    throw lastError ?? const ChatApiException('Request failed.');
  }

  /// Sends [message] to POST /chat/stream and yields the reply as it arrives.
  ///
  /// The stream always ends with either [ChatStreamDone] or [ChatStreamError].
  /// Failures never throw: a server error event, an HTTP or network failure,
  /// or a connection that closes before `done` all come out as an error event.
  /// There is no retry here, because a half-shown reply cannot be restarted.
  Stream<ChatStreamEvent> streamMessage(
    String message, {
    bool fail = false,
  }) async* {
    final Response<ResponseBody> response;
    try {
      response = await _dio.post<ResponseBody>(
        '/chat/stream',
        data: {'message': message},
        queryParameters: fail ? const {'fail': 'true'} : null,
        options: Options(
          responseType: ResponseType.stream,
          headers: const {'Accept': 'text/event-stream'},
          // The server may spend a while retrying before the first delta.
          receiveTimeout: const Duration(seconds: 45),
        ),
      );
    } on DioException catch (error) {
      yield ChatStreamError(_describeDioError(error));
      return;
    }

    final body = response.data;
    if (body == null) {
      yield const ChatStreamError('Empty response from server.');
      return;
    }

    try {
      await for (final data in _sseData(body.stream)) {
        final event = _decodeStreamEvent(data);
        if (event == null) continue;
        yield event;
        if (event is! ChatStreamDelta) return;
      }
    } on FormatException {
      yield const ChatStreamError('Unexpected response from server.');
      return;
    } on DioException catch (error) {
      yield ChatStreamError(_describeDioError(error));
      return;
    } catch (_) {
      yield const ChatStreamError('The connection to the server was lost.');
      return;
    }

    yield const ChatStreamError('The reply ended before it was finished.');
  }

  /// Splits a byte stream into the `data:` payload of each SSE event.
  ///
  /// Bytes are decoded as UTF-8 in chunks, so a character split across two
  /// network chunks is handled. An event only counts once its blank line has
  /// arrived; a partial event at the end of the stream is dropped.
  Stream<String> _sseData(Stream<List<int>> bytes) async* {
    var buffer = '';
    await for (final text in utf8.decoder.bind(bytes)) {
      buffer = (buffer + text).replaceAll('\r\n', '\n');
      var end = buffer.indexOf('\n\n');
      while (end != -1) {
        final block = buffer.substring(0, end);
        buffer = buffer.substring(end + 2);
        final data = _dataOf(block);
        if (data != null) yield data;
        end = buffer.indexOf('\n\n');
      }
    }
  }

  String? _dataOf(String block) {
    final lines = <String>[];
    for (final line in block.split('\n')) {
      if (!line.startsWith('data:')) continue;
      final value = line.substring('data:'.length);
      lines.add(value.startsWith(' ') ? value.substring(1) : value);
    }
    return lines.isEmpty ? null : lines.join('\n');
  }

  /// Returns null for event types this client does not know about.
  ChatStreamEvent? _decodeStreamEvent(String data) {
    final json = jsonDecode(data);
    if (json is! Map<String, dynamic>) {
      throw const FormatException('Event is not an object.');
    }
    switch (json['type']) {
      case 'delta':
        final text = json['text'];
        if (text is! String) throw const FormatException('Delta has no text.');
        return ChatStreamDelta(text);
      case 'done':
        final source = json['source'];
        if (source is! String) {
          throw const FormatException('Done has no source.');
        }
        return ChatStreamDone(source);
      case 'error':
        final message = json['message'];
        return ChatStreamError(
          message is String ? message : 'The reply failed.',
        );
      default:
        return null;
    }
  }

  Future<ChatResult> _sendOnce(String message, {required bool fail}) async {
    try {
      final response = await _dio.post<Map<String, dynamic>>(
        '/chat',
        data: {'message': message},
        queryParameters: fail ? const {'fail': 'true'} : null,
      );

      final data = response.data;
      if (data == null) {
        throw const ChatApiException('Empty response from server.');
      }

      final reply = data['reply'];
      final source = data['source'];
      if (reply is! String || source is! String) {
        throw const ChatApiException('Unexpected response shape from server.');
      }

      return ChatResult(reply: reply, source: source);
    } on DioException catch (error) {
      throw ChatApiException(
        _describeDioError(error),
        retryable: _isRetryable(error),
      );
    }
  }

  /// Sends [request] to POST /ask and returns the full answer.
  ///
  /// This is a plain request, not a stream. A refusal is a normal answer
  /// (`grounded` false), not an error. Failures throw [ChatApiException]; the
  /// screen offers the retry, so there is no automatic one here.
  Future<AskResponse> ask(AskRequest request) async {
    try {
      final response = await _dio.post<Object?>(
        '/ask',
        data: request.toJson(),
        // Retrieval and the model both run before the first byte comes back.
        options: Options(receiveTimeout: const Duration(seconds: 45)),
      );
      return AskResponse.fromJson(response.data);
    } on DioException catch (error) {
      throw ChatApiException(
        _describeDioError(error),
        retryable: _isRetryable(error),
      );
    } on FormatException {
      throw const ChatApiException('Unexpected response shape from server.');
    }
  }

  /// Sends [request] to POST /ask/voice and returns what was heard and the answer.
  ///
  /// Transcription and the answer both happen before the reply, so the timeout
  /// is the same generous one /ask uses. Failures throw [ChatApiException].
  Future<AskVoiceResponse> askVoice(AskVoiceRequest request) async {
    try {
      final response = await _dio.post<Object?>(
        '/ask/voice',
        data: request.toJson(),
        options: Options(receiveTimeout: const Duration(seconds: 60)),
      );
      return AskVoiceResponse.fromJson(response.data);
    } on DioException catch (error) {
      throw ChatApiException(
        _describeDioError(error),
        retryable: _isRetryable(error),
      );
    } on FormatException {
      throw const ChatApiException('Unexpected response shape from server.');
    }
  }

  /// Sends [request] to POST /ask/stream and yields the answer as it arrives.
  ///
  /// The stream always ends with [AskStreamDone] or [AskStreamError]. Failures
  /// never throw: an error event, an HTTP or network failure, or a connection
  /// that closes before the end all come out as an error event. A question the
  /// documents do not cover is one refusal event and then the end of the
  /// stream. There is no retry, because a half-shown answer cannot be restarted.
  Stream<AskStreamEvent> streamAsk(AskRequest request) async* {
    final Response<ResponseBody> response;
    try {
      response = await _dio.post<ResponseBody>(
        '/ask/stream',
        data: request.toJson(),
        options: Options(
          responseType: ResponseType.stream,
          headers: const {'Accept': 'text/event-stream'},
          // Retrieval and the model both run before the first byte comes back.
          receiveTimeout: const Duration(seconds: 45),
        ),
      );
    } on DioException catch (error) {
      yield AskStreamError(_describeDioError(error));
      return;
    }

    final body = response.data;
    if (body == null) {
      yield const AskStreamError('Empty response from server.');
      return;
    }

    var refused = false;
    try {
      await for (final data in _sseData(body.stream)) {
        final event = _decodeAskEvent(data);
        if (event == null) continue;
        if (event is AskStreamRefusal) refused = true;
        yield event;
        if (event is AskStreamDone || event is AskStreamError) return;
      }
    } on FormatException {
      yield const AskStreamError('Unexpected response from server.');
      return;
    } on DioException catch (error) {
      yield AskStreamError(_describeDioError(error));
      return;
    } catch (_) {
      yield const AskStreamError('The connection to the server was lost.');
      return;
    }

    // A refusal for a question the documents do not cover has no done event.
    yield refused
        ? const AskStreamDone()
        : const AskStreamError('The answer ended before it was finished.');
  }

  /// Returns null for event types this client does not know about.
  AskStreamEvent? _decodeAskEvent(String data) {
    final json = jsonDecode(data);
    if (json is! Map<String, dynamic>) {
      throw const FormatException('Event is not an object.');
    }
    switch (json['type']) {
      case 'delta':
        final text = json['text'];
        if (text is! String) throw const FormatException('Delta has no text.');
        return AskStreamDelta(text);
      case 'sources':
        final sources = json['sources'];
        if (sources is! List) {
          throw const FormatException('Sources is not a list.');
        }
        return AskStreamSources(sources.map(Citation.fromJson).toList());
      case 'refusal':
        final answer = json['answer'];
        if (answer is! String) {
          throw const FormatException('Refusal has no answer.');
        }
        return AskStreamRefusal(answer);
      case 'done':
        return const AskStreamDone();
      case 'error':
        final message = json['message'];
        return AskStreamError(
          message is String ? message : 'The answer failed.',
        );
      default:
        return null;
    }
  }

  /// Gets the files [user] has ingested, with their chunk counts.
  Future<List<DocumentInfo>> listDocuments(String user) async {
    try {
      final response = await _dio.get<Object?>(
        '/documents',
        queryParameters: {'user': user},
      );
      return documentsFromJson(response.data);
    } on DioException catch (error) {
      throw ChatApiException(
        _describeDioError(error),
        retryable: _isRetryable(error),
      );
    } on FormatException {
      throw const ChatApiException('Unexpected response shape from server.');
    }
  }

  /// Gets [user]'s proposals, newest first.
  Future<List<AgentProposal>> listProposals(String user) async {
    try {
      final response = await _dio.get<Object?>(
        '/agent/proposals',
        queryParameters: {'user': user},
      );
      return proposalsFromJson(response.data);
    } on DioException catch (error) {
      throw _describeAgentError(error);
    } on FormatException {
      throw const ChatApiException('Unexpected response shape from server.');
    }
  }

  /// Sends [goal] to POST /agent/propose and returns the pending proposal.
  ///
  /// The agent only drafts and stores the proposal; nothing is sent to GitHub.
  Future<AgentProposal> proposeProposal(String goal, String user) async {
    try {
      final response = await _dio.post<Object?>(
        '/agent/propose',
        data: {'goal': goal, 'user': user},
        // The graph may run several tool and model turns before answering.
        options: Options(receiveTimeout: const Duration(seconds: 90)),
      );
      return AgentProposal.fromJson(response.data);
    } on DioException catch (error) {
      throw _describeAgentError(error);
    } on FormatException {
      throw const ChatApiException('Unexpected response shape from server.');
    }
  }

  /// Approves a proposal with POST /agent/execute, which makes the server
  /// create the issue. The server sends one request to GitHub per proposal and
  /// answers a repeat with the stored result, so approving again is safe.
  ///
  /// There is no automatic retry: the screen offers it after a failure.
  Future<AgentProposal> approveProposal(String id, String user) {
    // The server calls GitHub before it answers.
    return _decide('/agent/execute', id, user, const Duration(seconds: 30));
  }

  /// Rejects a pending proposal with POST /agent/reject. Nothing is sent to
  /// GitHub.
  Future<AgentProposal> rejectProposal(String id, String user) {
    return _decide('/agent/reject', id, user, null);
  }

  Future<AgentProposal> _decide(
    String path,
    String id,
    String user,
    Duration? receiveTimeout,
  ) async {
    try {
      final response = await _dio.post<Object?>(
        path,
        data: {'proposal_id': id, 'user': user},
        options: receiveTimeout == null
            ? null
            : Options(receiveTimeout: receiveTimeout),
      );
      return AgentProposal.fromJson(response.data);
    } on DioException catch (error) {
      throw _describeAgentError(error);
    } on FormatException {
      throw const ChatApiException('Unexpected response shape from server.');
    }
  }

  /// The agent endpoints answer with a fixed, readable detail ('GitHub
  /// rejected the token...', 'This proposal was rejected.'), so it is shown as
  /// is. Without one, the generic message is used.
  ChatApiException _describeAgentError(DioException error) {
    final data = error.response?.data;
    final detail = data is Map ? data['detail'] : null;
    return ChatApiException(
      detail is String && detail.isNotEmpty
          ? detail
          : _describeDioError(error),
      retryable: _isRetryable(error),
      statusCode: error.response?.statusCode,
    );
  }

  bool _isRetryable(DioException error) {
    final status = error.response?.statusCode;
    if (status != null) {
      return status >= 500;
    }
    return error.type == DioExceptionType.connectionTimeout ||
        error.type == DioExceptionType.receiveTimeout ||
        error.type == DioExceptionType.sendTimeout ||
        error.type == DioExceptionType.connectionError;
  }

  String _describeDioError(DioException error) {
    final status = error.response?.statusCode;
    if (status == 422) {
      return 'Message was rejected (blank or too long).';
    }
    if (status == 429) {
      return 'The model is rate limited right now. Try again in a minute.';
    }
    if (status != null) {
      return 'Server error ($status).';
    }
    if (error.type == DioExceptionType.connectionTimeout ||
        error.type == DioExceptionType.receiveTimeout ||
        error.type == DioExceptionType.sendTimeout) {
      return 'Request timed out. Is the API running?';
    }
    if (error.type == DioExceptionType.connectionError) {
      return 'Could not connect to $_baseUrl. Is the API running?';
    }
    return 'Network error: ${error.message ?? error.type.name}';
  }
}

class ChatApiException implements Exception {
  const ChatApiException(
    this.message, {
    this.retryable = false,
    this.statusCode,
  });

  final String message;
  final bool retryable;
  final int? statusCode;

  @override
  String toString() => message;
}
