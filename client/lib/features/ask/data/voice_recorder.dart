import 'dart:io';
import 'dart:typed_data';

import 'package:record/record.dart';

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

  /// Stop and return the WAV bytes, or null when nothing was captured.
  Future<Uint8List?> stop();

  Future<void> dispose();
}

/// The real recorder: 16 kHz mono WAV, which the server checks and sends on.
class DeviceRecorder implements QuestionRecorder {
  DeviceRecorder({AudioRecorder? recorder})
      : _recorder = recorder ?? AudioRecorder();

  static const RecordConfig _config = RecordConfig(
    encoder: AudioEncoder.wav,
    sampleRate: 16000,
    numChannels: 1,
  );

  final AudioRecorder _recorder;

  @override
  Future<bool> hasPermission() => _recorder.hasPermission();

  @override
  Future<void> start() async {
    if (await _recorder.isRecording()) return;
    // The plugin writes the clip to a file, so each recording gets its own
    // name in the app's temporary directory.
    final stamp = DateTime.now().millisecondsSinceEpoch;
    final path = '${Directory.systemTemp.path}/question-$stamp.wav';
    await _recorder.start(_config, path: path);
  }

  @override
  Future<Uint8List?> stop() async {
    final path = await _recorder.stop();
    if (path == null) return null;
    final file = File(path);
    if (!await file.exists()) return null;
    return file.readAsBytes();
  }

  @override
  Future<void> dispose() => _recorder.dispose();
}
