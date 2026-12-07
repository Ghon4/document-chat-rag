import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/core/theme.dart';
import 'package:python_ai_client/features/ask/data/ask_repository.dart';
import 'package:python_ai_client/features/ask/data/voice_recorder.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';
import 'package:python_ai_client/features/ask/presentation/ask_screen.dart';

import '../../../support/fake_api.dart';

/// A recorder that answers with fixed bytes and counts what the screen asks it.
class FakeRecorder implements QuestionRecorder {
  FakeRecorder({this.allowed = true, this.bytes, this.fails = false});

  bool allowed;
  bool fails;
  Uint8List? bytes;
  int starts = 0;
  int stops = 0;
  bool disposed = false;

  @override
  Future<bool> hasPermission() async => allowed;

  @override
  Future<void> start() async {
    if (fails) throw StateError('no microphone');
    starts++;
  }

  @override
  Future<Uint8List?> stop() async {
    stops++;
    return bytes;
  }

  @override
  Future<void> dispose() async {
    disposed = true;
  }
}

void main() {
  late Completer<AskVoiceResponse> pending;
  late FakeApi api;
  late FakeRecorder recorder;

  final wav = Uint8List.fromList(List<int>.generate(320, (i) => i % 256));

  Future<void> pumpScreen(
    WidgetTester tester, {
    Uint8List? bytes,
    bool allowed = true,
  }) {
    pending = Completer<AskVoiceResponse>();
    api = FakeApi(onVoice: (request) => pending.future);
    recorder = FakeRecorder(allowed: allowed, bytes: bytes ?? wav);
    return tester.pumpWidget(
      MaterialApp(
        theme: buildLightTheme(),
        home: AskScreen(
          repository: AskRepository(api: api),
          recorder: recorder,
          user: 'alice',
        ),
      ),
    );
  }

  Future<void> startAndStop(WidgetTester tester) async {
    await tester.tap(find.byKey(const Key('mic-button')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('mic-button')));
    await tester.pump();
  }

  testWidgets('the mic starts a recording and the screen says so', (
    tester,
  ) async {
    await pumpScreen(tester);

    expect(find.byKey(const Key('recording-line')), findsNothing);

    await tester.tap(find.byKey(const Key('mic-button')));
    await tester.pump();

    expect(recorder.starts, 1);
    expect(find.byKey(const Key('recording-line')), findsOneWidget);
    expect(find.byIcon(Icons.stop), findsOneWidget);
    expect(api.voiced, isEmpty);
  });

  testWidgets('stopping sends the WAV as base64 and shows the transcript', (
    tester,
  ) async {
    await pumpScreen(tester);
    await startAndStop(tester);

    expect(recorder.stops, 1);
    expect(api.voiced, hasLength(1));
    expect(api.voiced.single.audio, base64Encode(wav));
    expect(api.voiced.single.mime, 'audio/wav');
    expect(api.voiced.single.user, 'alice');
    expect(find.byKey(const Key('recording-line')), findsNothing);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);

    pending.complete(
      const AskVoiceResponse(
        transcript: 'What is a fixture?',
        answer: 'A fixture provides test data.',
        sources: [fixtureCitation],
        grounded: true,
      ),
    );
    await tester.pump();

    expect(find.byKey(const Key('voice-transcript')), findsOneWidget);
    expect(find.text('Heard: What is a fixture?'), findsOneWidget);
    expect(find.text('A fixture provides test data.'), findsOneWidget);
    expect(find.text('pytest-fixtures.md, chunk 3'), findsOneWidget);
    expect(find.byKey(const Key('refusal-card')), findsNothing);

    final heardY = tester
        .getTopLeft(find.byKey(const Key('voice-transcript')))
        .dy;
    final bubbleY = tester.getTopLeft(find.byKey(const Key('user-bubble'))).dy;
    final answerY = tester
        .getTopLeft(find.text('A fixture provides test data.'))
        .dy;
    expect(heardY, greaterThan(bubbleY));
    expect(answerY, greaterThan(heardY));
  });

  testWidgets('a spoken question that is refused says what was heard', (
    tester,
  ) async {
    await pumpScreen(tester);
    await startAndStop(tester);

    pending.complete(
      const AskVoiceResponse(
        transcript: 'What is the capital of Australia?',
        answer: 'I do not have that in the ingested documents.',
        sources: [],
        grounded: false,
      ),
    );
    await tester.pump();

    expect(find.text('Heard: What is the capital of Australia?'), findsOneWidget);
    expect(find.byKey(const Key('refusal-card')), findsOneWidget);
    expect(find.text('Sources'), findsNothing);
  });

  testWidgets('a refused microphone is reported and nothing is recorded', (
    tester,
  ) async {
    await pumpScreen(tester, allowed: false);

    await tester.tap(find.byKey(const Key('mic-button')));
    await tester.pump();

    expect(recorder.starts, 0);
    expect(api.voiced, isEmpty);
    expect(find.byKey(const Key('recording-line')), findsNothing);
    expect(
      find.text('The microphone is not allowed. Turn it on in the device settings.'),
      findsOneWidget,
    );
  });

  testWidgets('an empty recording is reported and not sent', (tester) async {
    await pumpScreen(tester, bytes: Uint8List(0));
    await startAndStop(tester);

    expect(api.voiced, isEmpty);
    expect(find.text('Nothing was recorded. Try again.'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);
  });

  testWidgets('a failed voice request shows the error card, not a transcript', (
    tester,
  ) async {
    await pumpScreen(tester);
    await startAndStop(tester);

    pending.completeError(
      const ChatApiException('The voice endpoint did not answer in time.'),
    );
    await tester.pump();

    expect(
      find.text('The voice endpoint did not answer in time.'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('voice-transcript')), findsNothing);
    expect(find.text('Retry'), findsOneWidget);
  });

  testWidgets('the recorder is disposed with the screen', (tester) async {
    await pumpScreen(tester);
    await tester.pumpWidget(const SizedBox());
    expect(recorder.disposed, isTrue);
  });
}
