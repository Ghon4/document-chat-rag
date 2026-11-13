import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/main.dart';

void main() {
  testWidgets('Chat screen renders send controls', (WidgetTester tester) async {
    await tester.pumpWidget(const PythonAiClientApp());

    expect(find.text('Mock chat'), findsOneWidget);
    expect(find.text('Send'), findsOneWidget);
    expect(find.text('Send a message to talk to the mock API.'), findsOneWidget);
  });
}
