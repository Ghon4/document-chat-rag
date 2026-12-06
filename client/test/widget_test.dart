import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/main.dart';

void main() {
  testWidgets('the app opens on the Ask screen', (WidgetTester tester) async {
    await tester.pumpWidget(const PythonAiClientApp());

    expect(find.text('Ask your documents'), findsOneWidget);
    expect(find.text('Ask question'), findsOneWidget);
    expect(find.text('Mock chat'), findsNothing);
  });

  testWidgets('Chat screen renders send controls', (WidgetTester tester) async {
    await tester.pumpWidget(const PythonAiClientApp());

    await tester.tap(find.descendant(
      of: find.byType(NavigationBar),
      matching: find.text('Chat'),
    ));
    await tester.pumpAndSettle();

    expect(find.text('Mock chat'), findsOneWidget);
    expect(find.text('Send'), findsOneWidget);
    expect(find.text('Send a message to talk to the mock API.'), findsOneWidget);
  });
}
