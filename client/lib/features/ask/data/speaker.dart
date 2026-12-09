import 'speaker_io.dart'
    if (dart.library.js_interop) 'speaker_web.dart'
    as device;

/// Reads an answer out loud with the voice the device already has.
///
/// The card talks to this, not to the browser, so a test can press the button
/// without a speaker. The web build uses the browser's own speech synthesis:
/// no service, no key, nothing to pay for. A platform without one reports
/// [supported] false and the button is not drawn.
abstract class Speaker {
  /// Whether this device can speak at all.
  bool get supported;

  /// Say [text], and complete when it finishes or is stopped.
  ///
  /// [onStarted] is called when sound actually begins. Until then the speaker
  /// is only getting ready, and the button should say so.
  Future<void> speak(String text, {void Function()? onStarted});

  /// Stop whatever is being said now.
  Future<void> stop();
}

/// The voice that ships with the device.
class DeviceSpeaker implements Speaker {
  const DeviceSpeaker();

  @override
  bool get supported => device.speechSupported();

  @override
  Future<void> speak(String text, {void Function()? onStarted}) {
    onStarted?.call();
    return device.speakText(text);
  }

  @override
  Future<void> stop() => device.stopSpeech();
}
