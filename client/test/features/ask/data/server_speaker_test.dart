import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/features/ask/data/server_speaker.dart';
import 'package:python_ai_client/features/ask/data/speaker.dart';

/// Answers every request with the same status and body, with no network.
class _StubAdapter implements HttpClientAdapter {
  _StubAdapter(this.status, this.body);

  final int status;
  final List<int> body;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async => ResponseBody.fromBytes(
    body,
    status,
    headers: {
      'content-type': ['audio/wav'],
    },
  );

  @override
  void close({bool force = false}) {}
}

class _RecordingSpeaker implements Speaker {
  int spoken = 0;
  int stopped = 0;
  final List<String> texts = <String>[];

  @override
  bool get supported => true;

  @override
  Future<void> speak(String text, {void Function()? onStarted}) async {
    onStarted?.call();
    spoken += 1;
    texts.add(text);
  }

  @override
  Future<void> stop() async {
    stopped += 1;
  }
}

ServerSpeaker _speaker({
  required int status,
  required List<int> body,
  required _RecordingSpeaker fallback,
  Future<bool> Function(Uint8List, void Function()?)? play,
}) {
  return ServerSpeaker(
    dio: Dio(BaseOptions(baseUrl: 'http://test'))
      ..httpClientAdapter = _StubAdapter(status, body),
    fallback: fallback,
    play: play ?? (bytes, _) async => true,
    stopPlayback: () async {},
  );
}

void main() {
  test('plays the audio the API returns', () async {
    final fallback = _RecordingSpeaker();
    final played = <Uint8List>[];
    final speaker = _speaker(
      status: 200,
      body: [82, 73, 70, 70],
      fallback: fallback,
      play: (bytes, _) async {
        played.add(bytes);
        return true;
      },
    );

    await speaker.speak('Read this.');

    expect(played.single, equals(Uint8List.fromList([82, 73, 70, 70])));
    expect(fallback.spoken, 0);
  });

  test('falls back to the device voice when the API fails', () async {
    final fallback = _RecordingSpeaker();
    final speaker = _speaker(status: 503, body: [], fallback: fallback);

    await speaker.speak('Read this.');

    expect(fallback.texts, equals(['Read this.']));
  });

  test('falls back when the API returns no audio', () async {
    final fallback = _RecordingSpeaker();
    final speaker = _speaker(status: 200, body: [], fallback: fallback);

    await speaker.speak('Read this.');

    expect(fallback.spoken, 1);
  });

  test('falls back when the browser will not play the bytes', () async {
    final fallback = _RecordingSpeaker();
    final speaker = _speaker(
      status: 200,
      body: [1, 2, 3],
      fallback: fallback,
      play: (bytes, _) async => false,
    );

    await speaker.speak('Read this.');

    expect(fallback.spoken, 1);
  });

  test(
    'a thrown request still falls back instead of failing the button',
    () async {
      final fallback = _RecordingSpeaker();
      final speaker = ServerSpeaker(
        dio: Dio(BaseOptions(baseUrl: 'http://test'))
          ..httpClientAdapter = _StubAdapter(500, []),
        fallback: fallback,
        play: (bytes, _) async => true,
        stopPlayback: () async {},
      );

      await speaker.speak('Read this.');

      expect(fallback.spoken, 1);
    },
  );

  test('stop stops both voices', () async {
    final fallback = _RecordingSpeaker();
    var stoppedPlayback = 0;
    final speaker = ServerSpeaker(
      dio: Dio(BaseOptions(baseUrl: 'http://test'))
        ..httpClientAdapter = _StubAdapter(200, [1]),
      fallback: fallback,
      play: (bytes, _) async => true,
      stopPlayback: () async => stoppedPlayback += 1,
    );

    await speaker.stop();

    expect(stoppedPlayback, 1);
    expect(fallback.stopped, 1);
  });

  test('reports that sound started only when playback begins', () async {
    final fallback = _RecordingSpeaker();
    final events = <String>[];
    final speaker = _speaker(
      status: 200,
      body: [1, 2, 3],
      fallback: fallback,
      play: (bytes, onStart) async {
        events.add('play');
        onStart?.call();
        return true;
      },
    );

    await speaker.speak('Read this.', onStarted: () => events.add('started'));

    expect(events, ['play', 'started']);
  });

  test(
    'a failed fetch reports started once, when the device voice begins',
    () async {
      final fallback = _RecordingSpeaker();
      final speaker = _speaker(status: 503, body: [], fallback: fallback);
      var started = 0;

      await speaker.speak('Read this.', onStarted: () => started += 1);

      expect(started, 1);
      expect(fallback.spoken, 1);
    },
  );

  test(
    'stopping while the audio is being made plays and says nothing',
    () async {
      final fallback = _RecordingSpeaker();
      var played = 0;
      var started = 0;
      final speaker = _speaker(
        status: 200,
        body: [1, 2, 3],
        fallback: fallback,
        play: (bytes, onStart) async {
          played += 1;
          return true;
        },
      );

      final pending = speaker.speak(
        'Read this.',
        onStarted: () => started += 1,
      );
      await speaker.stop();
      await pending;

      expect(played, 0);
      expect(started, 0);
      expect(fallback.spoken, 0);
    },
  );
}
