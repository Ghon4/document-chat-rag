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

  @override
  Future<void> speak(String text) {
    spoken.add(text);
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

AskResponse answer(String text) => AskResponse(
      answer: text,
      sources: const [],
      grounded: true,
    );

Widget wrap(Widget child) => MaterialApp(home: Scaffold(body: child));

void main() {
  testWidgets('the button is hidden when the device has no voice', (tester) async {
    final speaker = FakeSpeaker(supported: false);

    await tester.pumpWidget(wrap(AnswerCard(response: answer('A note.'), speaker: speaker)));

    expect(find.byKey(const Key('speak-answer')), findsNothing);
    expect(speaker.spoken, isEmpty);
  });

  testWidgets('pressing it reads the answer, pressing again stops it', (tester) async {
    final speaker = FakeSpeaker();

    await tester.pumpWidget(
      wrap(AnswerCard(response: answer('Use a fixture for that.'), speaker: speaker)),
    );
    expect(find.text('Speak'), findsOneWidget);

    await tester.tap(find.byKey(const Key('speak-answer')));
    await tester.pump();

    expect(speaker.spoken, ['Use a fixture for that.']);
    expect(find.text('Stop'), findsOneWidget);

    await tester.tap(find.byKey(const Key('speak-answer')));
    await tester.pump();

    expect(speaker.stops, 1);
    expect(find.text('Speak'), findsOneWidget);
  });

  testWidgets('an answer that is only whitespace offers nothing to read', (tester) async {
    final speaker = FakeSpeaker();

    await tester.pumpWidget(wrap(AnswerCard(response: answer('   '), speaker: speaker)));

    expect(find.byKey(const Key('speak-answer')), findsNothing);
  });
}
