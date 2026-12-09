import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:python_ai_client/features/ask/domain/ask_models.dart';
import 'package:python_ai_client/features/ask/data/speaker.dart';
import 'package:python_ai_client/features/ask/presentation/answer_card.dart';

/// A speaker that records what it was asked to say and never finishes on its
/// own, so the button stays in its speaking state until the test stops it.
class FakeSpeaker implements Speaker {
  FakeSpeaker({this.supported = true});

  @override
  final bool supported;

  final List<String> spoken = <String>[];
  int stops = 0;
  Completer<void>? _reading;
  void Function()? _onStarted;

  /// The sound begins.
  void begin() => _onStarted?.call();

  @override
  Future<void> speak(String text, {void Function()? onStarted}) {
    spoken.add(text);
    _onStarted = onStarted;
    final reading = Completer<void>();
    _reading = reading;
    return reading.future;
  }

  @override
  Future<void> stop() async {
    stops++;
    final reading = _reading;
    if (reading != null && !reading.isCompleted) reading.complete();
  }
}

AskResponse answer(String text) =>
    AskResponse(answer: text, sources: const [], grounded: true);

Widget wrap(Widget child) => MaterialApp(home: Scaffold(body: child));

void main() {
  testWidgets('the button is hidden when the device has no voice', (
    tester,
  ) async {
    final speaker = FakeSpeaker(supported: false);

    await tester.pumpWidget(
      wrap(AnswerCard(response: answer('A note.'), speaker: speaker)),
    );

    expect(find.byKey(const Key('speak-answer')), findsNothing);
    expect(speaker.spoken, isEmpty);
  });

  testWidgets('pressing it reads the answer, pressing again stops it', (
    tester,
  ) async {
    final speaker = FakeSpeaker();

    await tester.pumpWidget(
      wrap(
        AnswerCard(
          response: answer('Use a fixture for that.'),
          speaker: speaker,
        ),
      ),
    );
    expect(find.text('Speak'), findsOneWidget);

    await tester.tap(find.byKey(const Key('speak-answer')));
    await tester.pump();

    expect(speaker.spoken, ['Use a fixture for that.']);
    expect(find.text('Preparing'), findsOneWidget);
    expect(find.text('Stop'), findsNothing);

    speaker.begin();
    await tester.pump();
    expect(find.text('Stop'), findsOneWidget);

    await tester.tap(find.byKey(const Key('speak-answer')));
    await tester.pump();

    expect(speaker.stops, 1);
    expect(find.text('Speak'), findsOneWidget);
  });

  testWidgets('an answer that is only whitespace offers nothing to read', (
    tester,
  ) async {
    final speaker = FakeSpeaker();

    await tester.pumpWidget(
      wrap(AnswerCard(response: answer('   '), speaker: speaker)),
    );

    expect(find.byKey(const Key('speak-answer')), findsNothing);
  });

  testWidgets(
    'shows Preparing, never Stop, until sound starts, and can cancel',
    (tester) async {
      final speaker = FakeSpeaker();

      await tester.pumpWidget(
        wrap(AnswerCard(response: answer('Wait for it.'), speaker: speaker)),
      );
      await tester.tap(find.byKey(const Key('speak-answer')));
      await tester.pump();

      expect(find.byKey(const Key('speak-preparing')), findsOneWidget);
      expect(find.text('Stop'), findsNothing);

      await tester.tap(find.byKey(const Key('speak-answer')));
      await tester.pump();

      expect(speaker.stops, 1);
      expect(find.text('Speak'), findsOneWidget);

      // A late start from the cancelled press changes nothing.
      speaker.begin();
      await tester.pump();
      expect(find.text('Speak'), findsOneWidget);
    },
  );

  testWidgets('the voice gets the first sentences without citations', (
    tester,
  ) async {
    final speaker = FakeSpeaker();

    await tester.pumpWidget(
      wrap(
        AnswerCard(
          response: answer(
            'Scopes are function and session (pytest-fixtures.md, chunk 11, [3]). '
            'Function is the default. A third sentence. A fourth.',
          ),
          speaker: speaker,
        ),
      ),
    );
    await tester.tap(find.byKey(const Key('speak-answer')));
    await tester.pump();

    expect(
      speaker.spoken.single,
      'Scopes are function and session. Function is the default.',
    );
    // The card still shows the whole answer, citations included.
    expect(find.textContaining('chunk 11'), findsOneWidget);
    expect(find.textContaining('A fourth'), findsOneWidget);
  });
}
