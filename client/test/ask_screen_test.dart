import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/ask_models.dart';
import 'package:python_ai_client/ask_screen.dart';
import 'package:python_ai_client/chat_api.dart';

import 'support/fake_api.dart';

void main() {
  late Completer<AskResponse> pending;
  late FakeApi api;

  // Built inside each test, not in setUp: a Completer made outside the widget
  // test's fake-async zone would not run the screen's continuation.
  Future<void> pumpScreen(WidgetTester tester) {
    pending = Completer<AskResponse>();
    api = FakeApi(onAsk: (request) => pending.future);
    return tester.pumpWidget(
      MaterialApp(home: AskScreen(api: api, user: 'alice')),
    );
  }

  Future<void> ask(WidgetTester tester, [String question = 'What is a fixture?']) async {
    await tester.enterText(find.byType(TextField), question);
    await tester.tap(find.text('Ask question'));
    await tester.pump();
  }

  testWidgets('starts idle with a prompt and no results', (tester) async {
    await pumpScreen(tester);

    expect(find.text('Ask a question about your documents.'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(api.asked, isEmpty);
  });

  testWidgets('a blank question is not sent', (tester) async {
    await pumpScreen(tester);

    await ask(tester, '   ');

    expect(api.asked, isEmpty);
    expect(find.text('Enter a question first.'), findsOneWidget);
  });

  testWidgets('sends the trimmed question for the user and shows loading',
      (tester) async {
    await pumpScreen(tester);

    await ask(tester, '  What is a fixture?  ');

    expect(api.asked, hasLength(1));
    expect(api.asked.single.question, 'What is a fixture?');
    expect(api.asked.single.user, 'alice');
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(tester.widget<TextField>(find.byType(TextField)).enabled, isFalse);
    expect(
      tester
          .widget<FilledButton>(find.widgetWithText(FilledButton, 'Ask question'))
          .onPressed,
      isNull,
    );
  });

  testWidgets('shows the answer with its citations under it', (tester) async {
    await pumpScreen(tester);
    await ask(tester);

    pending.complete(groundedAnswer);
    await tester.pump();

    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(find.text('A fixture provides test data.'), findsOneWidget);
    expect(find.text('Sources'), findsOneWidget);
    expect(find.text('pytest-fixtures.md, chunk 3'), findsOneWidget);
    expect(find.text('pytest-fixtures.md, chunk 4'), findsOneWidget);
    expect(find.byKey(const Key('refusal-card')), findsNothing);
    expect(find.text('Retry'), findsNothing);

    final answerY = tester.getTopLeft(find.text('A fixture provides test data.')).dy;
    final sourceY = tester.getTopLeft(find.text('pytest-fixtures.md, chunk 3')).dy;
    expect(sourceY, greaterThan(answerY));
  });

  testWidgets('tapping a citation shows the stored chunk', (tester) async {
    await pumpScreen(tester);
    await ask(tester);
    pending.complete(groundedAnswer);
    await tester.pump();

    expect(find.text('Fixtures can be shared through conftest.py.'), findsNothing);

    await tester.tap(find.text('pytest-fixtures.md, chunk 4'));
    await tester.pumpAndSettle();

    final sheet = find.byKey(const Key('chunk-sheet'));
    expect(sheet, findsOneWidget);
    expect(
      find.descendant(of: sheet, matching: find.text('pytest-fixtures.md')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: sheet, matching: find.text('Chunk 4')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: sheet,
        matching: find.text('Fixtures can be shared through conftest.py.'),
      ),
      findsOneWidget,
    );
  });

  testWidgets('a refusal is its own neutral card, with no citations or error',
      (tester) async {
    await pumpScreen(tester);
    await ask(tester, 'What is the weather?');

    pending.complete(refusal);
    await tester.pump();

    final card = find.byKey(const Key('refusal-card'));
    expect(card, findsOneWidget);
    expect(
      find.descendant(
        of: card,
        matching: find.text('I do not have that in the ingested documents.'),
      ),
      findsOneWidget,
    );
    expect(find.text('Sources'), findsNothing);
    expect(find.byKey(const Key('error-state')), findsNothing);
    expect(find.text('Retry'), findsNothing);

    // Not drawn in the error colours.
    final errorColor = Theme.of(tester.element(card)).colorScheme.error;
    final text = tester.widget<Text>(
      find.text('I do not have that in the ingested documents.'),
    );
    expect(text.style?.color, isNot(errorColor));
    final material = tester.widget<Card>(card);
    expect(
      material.color,
      isNot(Theme.of(tester.element(card)).colorScheme.errorContainer),
    );
  });

  testWidgets('an error shows its message and a retry that asks again',
      (tester) async {
    await pumpScreen(tester);
    await ask(tester);

    pending.completeError(const ChatApiException('Server error (503).'));
    await tester.pump();

    expect(find.byKey(const Key('error-state')), findsOneWidget);
    expect(find.text('Server error (503).'), findsOneWidget);
    expect(find.text('Retry'), findsOneWidget);
    expect(find.byKey(const Key('refusal-card')), findsNothing);
    expect(find.text('Sources'), findsNothing);

    pending = Completer<AskResponse>();
    await tester.tap(find.text('Retry'));
    await tester.pump();

    expect(api.asked, hasLength(2));
    expect(api.asked.last.question, 'What is a fixture?');
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(find.text('Server error (503).'), findsNothing);

    pending.complete(groundedAnswer);
    await tester.pump();

    expect(find.text('A fixture provides test data.'), findsOneWidget);
    expect(find.byKey(const Key('error-state')), findsNothing);
  });

  testWidgets('an unexpected failure is still shown, not swallowed',
      (tester) async {
    await pumpScreen(tester);
    await ask(tester);

    pending.completeError(StateError('boom'));
    await tester.pump();

    expect(find.byKey(const Key('error-state')), findsOneWidget);
    expect(find.text('Something went wrong. Please try again.'), findsOneWidget);
    expect(find.text('Retry'), findsOneWidget);
  });

  testWidgets('a new question clears the previous answer', (tester) async {
    await pumpScreen(tester);
    await ask(tester);
    pending.complete(groundedAnswer);
    await tester.pump();

    pending = Completer<AskResponse>();
    await ask(tester, 'Something else?');

    expect(find.text('A fixture provides test data.'), findsNothing);
    expect(find.text('Sources'), findsNothing);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
  });
}
