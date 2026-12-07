/// Off the web there is no voice without a plugin, and this app carries none.
/// The button stays hidden on the phone rather than promising a voice the
/// build cannot give.
bool speechSupported() => false;

Future<void> speakText(String text) async {
  throw UnsupportedError('This build has no device voice.');
}

Future<void> stopSpeech() async {}
