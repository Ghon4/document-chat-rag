import 'dart:async';
import 'dart:js_interop';

import 'package:web/web.dart' as web;

/// The browser's own speech synthesis, or null where the browser has none.
///
/// Read once: on a browser without it the getter throws, and the card should
/// simply not offer the button.
final web.SpeechSynthesis? _synthesis = _findSynthesis();

web.SpeechSynthesis? _findSynthesis() {
  try {
    return web.window.speechSynthesis;
  } catch (_) {
    return null;
  }
}

bool speechSupported() => _synthesis != null;

/// The answers are written in English, so the voice is asked for in English.
///
/// Left unset, the browser falls back to the device default, which on a phone
/// set to Arabic reads the English answer in an Arabic accent.
const String _speechLang = 'en-US';

/// Says [text] and completes when the voice stops, so the button can show
/// "Stop" for as long as the answer is being read.
Future<void> speakText(String text) {
  final synthesis = _synthesis;
  if (synthesis == null) return Future<void>.value();
  // One answer at a time: a second press replaces the first.
  synthesis.cancel();
  final utterance = web.SpeechSynthesisUtterance(text)..lang = _speechLang;
  final finished = Completer<void>();
  void finish(web.Event _) {
    if (!finished.isCompleted) finished.complete();
  }

  utterance.onend = finish.toJS;
  utterance.onerror = finish.toJS;
  synthesis.speak(utterance);
  return finished.future;
}

Future<void> stopSpeech() async {
  _synthesis?.cancel();
}
