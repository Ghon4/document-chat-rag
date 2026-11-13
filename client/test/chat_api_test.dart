import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/chat_api.dart';

void main() {
  test('ChatApi returns mock reply from local API', () async {
    final api = ChatApi(baseUrl: 'http://127.0.0.1:8000');
    final result = await api.sendMessage('hello from flutter test');

    expect(result.reply, isNotEmpty);
    expect(result.source, 'mock');
  }, skip: false);

  test('ChatApi surfaces a handled connection error', () async {
    final api = ChatApi(baseUrl: 'http://127.0.0.1:59999');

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
}
