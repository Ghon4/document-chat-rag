import 'dart:typed_data';

/// Off the web, playing returned audio needs a plugin and this app carries
/// none, so the card keeps using the device voice where the platform has one.
bool playbackSupported() => false;

Future<bool> playAudioBytes(
  Uint8List bytes, [
  void Function()? onStart,
]) async => false;

Future<void> stopPlayback() async {}
