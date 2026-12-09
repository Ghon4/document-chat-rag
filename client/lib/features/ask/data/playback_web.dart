import 'dart:async';
import 'dart:js_interop';
import 'dart:typed_data';

import 'package:web/web.dart' as web;

/// The browser can play the audio the API returns.
bool playbackSupported() => true;

web.HTMLAudioElement? _playing;
String? _objectUrl;
void Function(bool played)? _finishCurrent;

/// Play WAV [bytes] and complete when they finish, or report false when the
/// browser will not play them so the caller can use the device voice instead.
///
/// [onStart] is called once the browser has begun playing, not before.
Future<bool> playAudioBytes(Uint8List bytes, [void Function()? onStart]) async {
  stopPlayback();
  final blob = web.Blob(
    [bytes.toJS].toJS,
    web.BlobPropertyBag(type: 'audio/wav'),
  );
  final url = web.URL.createObjectURL(blob);
  final audio = web.HTMLAudioElement()..src = url;
  _playing = audio;
  _objectUrl = url;

  final finished = Completer<bool>();
  void finish(bool played) {
    if (finished.isCompleted) return;
    _release();
    _finishCurrent = null;
    finished.complete(played);
  }

  _finishCurrent = finish;

  audio.onended = ((web.Event _) => finish(true)).toJS;
  audio.onerror = ((web.Event _) => finish(false)).toJS;
  try {
    await audio.play().toDart;
    if (!finished.isCompleted) onStart?.call();
  } catch (_) {
    // Autoplay refused, or the bytes were not audio after all.
    finish(false);
  }
  return finished.future;
}

/// Stop whatever is playing now.
Future<void> stopPlayback() async {
  final audio = _playing;
  if (audio != null) {
    audio.pause();
  }
  // Complete the pending play so whoever waits on it is not left hanging.
  final finish = _finishCurrent;
  if (finish != null) {
    finish(true);
  } else {
    _release();
  }
}

void _release() {
  final url = _objectUrl;
  if (url != null) {
    web.URL.revokeObjectURL(url);
  }
  _playing = null;
  _objectUrl = null;
}
