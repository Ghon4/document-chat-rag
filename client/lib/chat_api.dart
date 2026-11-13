import 'package:dio/dio.dart';

import 'config.dart';

class ChatResult {
  const ChatResult({required this.reply, required this.source});

  final String reply;
  final String source;
}

class ChatApi {
  ChatApi({Dio? dio, String? baseUrl})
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

  Future<ChatResult> sendMessage(String message) async {
    try {
      final response = await _dio.post<Map<String, dynamic>>(
        '/chat',
        data: {'message': message},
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
      throw ChatApiException(_describeDioError(error));
    }
  }

  String _describeDioError(DioException error) {
    final status = error.response?.statusCode;
    if (status == 422) {
      return 'Message was rejected (blank or too long).';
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
      return 'Could not connect to $apiBaseUrl. Is the API running?';
    }
    return 'Network error: ${error.message ?? error.type.name}';
  }
}

class ChatApiException implements Exception {
  const ChatApiException(this.message);

  final String message;

  @override
  String toString() => message;
}
