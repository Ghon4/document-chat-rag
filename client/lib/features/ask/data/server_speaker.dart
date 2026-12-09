import 'dart:typed_data';

import 'package:dio/dio.dart';

import '../../../core/config.dart';
import 'playback_io.dart' if (dart.library.js_interop) 'playback_web.dart'
    as playback;
import 'speaker.dart';

/// Plays the answer with the speech model, and falls back to the device voice
/// without a word when the API cannot give it audio.
///
/// The fallback is the point: the button never dead-ends. If the request
/// fails, times out, is rate limited, or the browser refuses to play the bytes,
/// the device reads the answer instead, exactly as it did before this existed.
class ServerSpeaker implements Speaker {
  ServerSpeaker({
    Dio? dio,
    String? baseUrl,
    Speaker fallback = const DeviceSpeaker(),
    Future<bool> Function(Uint8List bytes)? play,
    Future<void> Function()? stopPlayback,
  })  : _dio = dio ?? Dio(BaseOptions(baseUrl: baseUrl ?? apiBaseUrl)),
        _fallback = fallback,
        _play = play ?? playback.playAudioBytes,
        _stop = stopPlayback ?? playback.stopPlayback;

  final Dio _dio;
  final Speaker _fallback;
  final Future<bool> Function(Uint8List bytes) _play;
  final Future<void> Function() _stop;

  @override
  bool get supported => playback.playbackSupported() || _fallback.supported;

  @override
  Future<void> speak(String text) async {
    try {
      final bytes = await _fetch(text);
      if (bytes != null && bytes.isNotEmpty && await _play(bytes)) return;
    } catch (_) {
      // Any failure at all falls through to the device voice.
    }
    await _fallback.speak(text);
  }

  @override
  Future<void> stop() async {
    await _stop();
    await _fallback.stop();
  }

  /// The spoken answer, or null when the API did not give audio back.
  Future<Uint8List?> _fetch(String text) async {
    final response = await _dio.post<List<int>>(
      '/ask/speak',
      data: {'text': text},
      options: Options(responseType: ResponseType.bytes),
    );
    if (response.statusCode != 200) return null;
    final data = response.data;
    if (data == null || data.isEmpty) return null;
    return Uint8List.fromList(data);
  }
}
