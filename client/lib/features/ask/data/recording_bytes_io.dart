import 'dart:io';
import 'dart:typed_data';

/// Where the recorder writes its clip on this platform.
String recordingPath() =>
    '${Directory.systemTemp.path}/question-${DateTime.now().millisecondsSinceEpoch}.wav';

/// Reads the clip the recorder wrote. On the phone it is already WAV.
Future<Uint8List?> readRecording(String path) async {
  final file = File(path);
  if (!await file.exists()) return null;
  return file.readAsBytes();
}

/// Nothing to convert off the web: the recorder wrote WAV itself.
Future<Uint8List> toWav(Uint8List bytes, {int sampleRate = 16000}) async =>
    bytes;
