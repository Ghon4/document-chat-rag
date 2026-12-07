import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:record/record.dart';

import 'recording_bytes_io.dart'
    if (dart.library.js_interop) 'recording_bytes_web.dart' as clip;

/// Records one spoken question and hands back the bytes to send.
///
/// The screen talks to this, not to the plugin, so a test can record without a
/// microphone. A recording that the device refuses to make throws, and the
/// screen shows the same error card it shows for any other failure.
abstract class QuestionRecorder {
  /// Whether the device lets us record. Asking here, before the first tap of
  /// record, keeps the permission dialog away from the middle of a question.
  Future<bool> hasPermission();

  /// Start recording. A second call while recording does nothing.
  Future<void> start();

  /// Stop and return 16 kHz mono WAV bytes, or null when nothing was captured.
  Future<Uint8List?> stop();

  Future<void> dispose();
}

/// The real recorder. The phone records WAV directly; a browser records the
/// only format it has (Opus) and the clip is turned into WAV before it is sent.
class DeviceRecorder implements QuestionRecorder {
  DeviceRecorder({AudioRecorder? recorder})
      : _recorder = recorder ?? AudioRecorder();

  static const RecordConfig _wavConfig = RecordConfig(
    encoder: AudioEncoder.wav,
    sampleRate: 16000,
    numChannels: 1,
  );

  static const RecordConfig _browserConfig = RecordConfig(
    encoder: AudioEncoder.opus,
    sampleRate: 48000,
    numChannels: 1,
  );

  final AudioRecorder _recorder;

  @override
  Future<bool> hasPermission() => _recorder.hasPermission();

  @override
  Future<void> start() async {
    if (await _recorder.isRecording()) return;
    await _recorder.start(
      kIsWeb ? _browserConfig : _wavConfig,
      path: clip.recordingPath(),
    );
  }

  @override
  Future<Uint8List?> stop() async {
    final path = await _recorder.stop();
    if (path == null) return null;
    final bytes = await clip.readRecording(path);
    if (bytes == null || bytes.isEmpty) return null;
    return clip.toWav(bytes);
  }

  @override
  Future<void> dispose() => _recorder.dispose();
}
