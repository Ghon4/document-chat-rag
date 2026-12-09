import 'dart:typed_data';

import 'package:dio/dio.dart';

import '../../../core/config.dart';
import 'playback_io.dart'
    if (dart.library.js_interop) 'playback_web.dart'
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
    Future<bool> Function(Uint8List bytes, void Function()? onStart)? play,
    Future<void> Function()? stopPlayback,
  }) : _dio = dio ?? Dio(BaseOptions(baseUrl: baseUrl ?? apiBaseUrl)),
       _fallback = fallback,
       _play = play ?? playback.playAudioBytes,
       _stop = stopPlayback ?? playback.stopPlayback;

  final Dio _dio;
  final Speaker _fallback;
  final Future<bool> Function(Uint8List bytes, void Function()? onStart) _play;
  int _run = 0;
  CancelToken? _cancel;
  final Future<void> Function() _stop;

  @override
  bool get supported => playback.playbackSupported() || _fallback.supported;

  @override
  Future<void> speak(String text, {void Function()? onStarted}) async {
    final run = ++_run;
    _cancel?.cancel();
    final token = _cancel = CancelToken();
    try {
      final bytes = await _fetch(text, token);
      // Stopped while the audio was being made: say nothing.
      if (run != _run) return;
      if (bytes != null && bytes.isNotEmpty && await _play(bytes, onStarted)) {
        return;
      }
    } catch (_) {
      // Any failure at all falls through to the device voice, unless the
      // person has already pressed Stop.
    }
    if (run != _run) return;
    onStarted?.call();
    await _fallback.speak(text);
  }

  @override
  Future<void> stop() async {
    _run += 1;
    _cancel?.cancel();
    await _stop();
    await _fallback.stop();
  }

  /// The spoken answer, or null when the API did not give audio back.
  Future<Uint8List?> _fetch(String text, CancelToken token) async {
    final response = await _dio.post<List<int>>(
      '/ask/speak',
      data: {'text': text},
      options: Options(responseType: ResponseType.bytes),
      cancelToken: token,
    );
    if (response.statusCode != 200) return null;
    final data = response.data;
    if (data == null || data.isEmpty) return null;
    return Uint8List.fromList(data);
  }
}
