import 'dart:js_interop';
import 'dart:typed_data';

import 'package:web/web.dart' as web;

import 'wav.dart';

/// Where the recorder writes its clip on this platform. The browser keeps it
/// as a blob, so the name is all it needs.
String recordingPath() =>
    'question-${DateTime.now().millisecondsSinceEpoch}.webm';

/// Reads the blob the browser recorder left behind.
Future<Uint8List?> readRecording(String path) async {
  final response = await web.window.fetch(path.toJS).toDart;
  final data = await response.arrayBuffer().toDart;
  return data.toDart.asUint8List();
}

/// Decodes the browser's Opus clip and returns 16 kHz mono WAV, which is what
/// the endpoint takes. The browser cannot record WAV itself.
Future<Uint8List> toWav(Uint8List bytes, {int sampleRate = 16000}) async {
  final context = web.AudioContext();
  // decodeAudioData detaches the buffer it is given, so hand it a copy.
  final copy = Uint8List.fromList(bytes);
  final buffer =
      await context.decodeAudioData(copy.buffer.toJS).toDart;
  final samples = buffer.getChannelData(0).toDart;
  final rate = buffer.sampleRate.round();
  await context.close().toDart;
  final resampled = resample(samples, rate, sampleRate);
  return wavFromPcm16(pcm16FromFloat(resampled), sampleRate: sampleRate);
}
