import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/core/theme.dart';
import 'package:python_ai_client/features/ask/data/ask_repository.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';
import 'package:python_ai_client/features/ask/presentation/ask_screen.dart';

import '../../../support/fake_api.dart';

void main() {
  late StreamController<AskStreamEvent> events;
  late FakeApi api;

  // Built inside each test: a controller made outside the widget test's
  // fake-async zone would not deliver its events.
  Future<void> pumpScreen(WidgetTester tester) {
    events = StreamController<AskStreamEvent>();
    api = FakeApi(onAskStream: (request) => events.stream);
    return tester.pumpWidget(
      MaterialApp(
        theme: buildLightTheme(),
        home: AskScreen(repository: AskRepository(api: api), user: 'alice'),
      ),
    );
  }

  Future<void> ask(WidgetTester tester) async {
    await tester.enterText(find.byType(TextField), 'What is a fixture?');
    await tester.tap(find.text('Ask question'));
    await tester.pump();
  }

  Future<void> send(WidgetTester tester, AskStreamEvent event) async {
    events.add(event);
    await tester.pump();
  }

  testWidgets('shows loading until the first words arrive', (tester) async {
    await pumpScreen(tester);
    await ask(tester);

    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(find.byKey(const Key('answer-card')), findsNothing);

    await send(tester, const AskStreamDelta('A fixture '));

    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(find.byKey(const Key('answer-card')), findsOneWidget);
  });

  testWidgets('the answer grows with each delta', (tester) async {
    await pumpScreen(tester);
    await ask(tester);

    await send(tester, const AskStreamDelta('A fixture '));
    expect(find.text('A fixture '), findsOneWidget);

    await send(tester, const AskStreamDelta('provides data.'));
    expect(find.text('A fixture provides data.'), findsOneWidget);
  });

  testWidgets('no sources show while the answer is still arriving', (
    tester,
  ) async {
    await pumpScreen(tester);
    await ask(tester);

    await send(tester, const AskStreamDelta('A fixture '));

    expect(find.text('Sources'), findsNothing);
    expect(find.byType(ActionChip), findsNothing);
  });

  testWidgets('the form is locked while streaming and free after done', (
    tester,
  ) async {
    await pumpScreen(tester);
    await ask(tester);
    await send(tester, const AskStreamDelta('A fixture '));

    expect(tester.widget<TextField>(find.byType(TextField)).enabled, isFalse);

    await send(tester, const AskStreamSources([fixtureCitation]));
    await send(tester, const AskStreamDone());

    expect(tester.widget<TextField>(find.byType(TextField)).enabled, isTrue);
  });

  testWidgets('sources land under the finished answer in the order they came', (
    tester,
  ) async {
    await pumpScreen(tester);
    await ask(tester);

    await send(tester, const AskStreamDelta('A fixture provides data.'));
    await send(
      tester,
      const AskStreamSources([conftestCitation, fixtureCitation]),
    );
    await send(tester, const AskStreamDone());

    expect(find.text('Sources'), findsOneWidget);
    final chips = find.byType(ActionChip);
    expect(chips, findsNWidgets(2));
    expect(
      tester
          .widgetList<ActionChip>(chips)
          .map((chip) => (chip.label as Text).data)
          .toList(),
      ['pytest-fixtures.md, chunk 4', 'pytest-fixtures.md, chunk 3'],
    );
    final answerY = tester.getTopLeft(find.text('A fixture provides data.')).dy;
    expect(tester.getTopLeft(find.text('Sources')).dy, greaterThan(answerY));
  });

  testWidgets('a refusal on its own is the refusal card', (tester) async {
    await pumpScreen(tester);
    await ask(tester);

    await send(
      tester,
      const AskStreamRefusal('I do not have that in the ingested documents.'),
    );
    await send(tester, const AskStreamDone());

    expect(find.byKey(const Key('refusal-card')), findsOneWidget);
    expect(
      find.text('I do not have that in the ingested documents.'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('answer-card')), findsNothing);
    expect(find.text('Sources'), findsNothing);
    expect(tester.widget<TextField>(find.byType(TextField)).enabled, isTrue);
  });

  testWidgets('a refusal after some words replaces them', (tester) async {
    await pumpScreen(tester);
    await ask(tester);

    await send(tester, const AskStreamDelta('I do not '));
    expect(find.byKey(const Key('answer-card')), findsOneWidget);

    await send(
      tester,
      const AskStreamRefusal('I do not have that in the ingested documents.'),
    );
    await send(tester, const AskStreamDone());

    expect(find.byKey(const Key('answer-card')), findsNothing);
    expect(find.byKey(const Key('refusal-card')), findsOneWidget);
    expect(find.text('I do not '), findsNothing);
  });

  testWidgets('an error part-way replaces the half answer with the message', (
    tester,
  ) async {
    await pumpScreen(tester);
    await ask(tester);

    await send(tester, const AskStreamDelta('A fixture '));
    await send(
      tester,
      const AskStreamError(
        'The language model is rate limited right now. Try again soon.',
      ),
    );

    expect(find.byKey(const Key('error-state')), findsOneWidget);
    expect(
      find.text('The language model is rate limited right now. Try again soon.'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('answer-card')), findsNothing);
    expect(find.text('Server error (502).'), findsNothing);
    expect(tester.widget<TextField>(find.byType(TextField)).enabled, isTrue);
  });

  testWidgets('retry after an error asks the same question again', (
    tester,
  ) async {
    await pumpScreen(tester);
    await ask(tester);
    await send(tester, const AskStreamError('Server error (503).'));

    events = StreamController<AskStreamEvent>();
    await tester.tap(find.text('Retry'));
    await tester.pump();

    expect(api.asked, hasLength(2));
    expect(api.asked.last.question, 'What is a fixture?');
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
  });

  testWidgets('a stream that throws shows the generic message', (tester) async {
    await pumpScreen(tester);
    await ask(tester);

    events.addError(StateError('boom'));
    await tester.pump();

    expect(
      find.text('Something went wrong. Please try again.'),
      findsOneWidget,
    );
  });

  testWidgets('leaving the screen mid-answer does not throw', (tester) async {
    await pumpScreen(tester);
    await ask(tester);
    await send(tester, const AskStreamDelta('A fixture '));

    await tester.pumpWidget(const SizedBox.shrink());
    events.add(const AskStreamDelta('provides data.'));
    await tester.pump();

    expect(tester.takeException(), isNull);
  });
}
