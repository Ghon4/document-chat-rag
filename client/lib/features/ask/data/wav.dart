import 'dart:typed_data';

/// Turns mono float samples into 16-bit PCM, the width the endpoint takes.
Uint8List pcm16FromFloat(Float32List samples) {
  final out = Uint8List(samples.length * 2);
  final view = ByteData.view(out.buffer);
  for (var i = 0; i < samples.length; i++) {
    final value = (samples[i].clamp(-1.0, 1.0) * 32767).round();
    view.setInt16(i * 2, value, Endian.little);
  }
  return out;
}

/// Averages [samples] down to [targetRate].
///
/// A browser records at 48 kHz, and sending that would triple the clip for no
/// gain, so the page brings it down to the 16 kHz mono the endpoint expects.
Float32List resample(Float32List samples, int sourceRate, int targetRate) {
  if (sourceRate == targetRate || samples.isEmpty) return samples;
  final ratio = sourceRate / targetRate;
  final length = (samples.length / ratio).floor();
  final out = Float32List(length);
  for (var i = 0; i < length; i++) {
    final start = (i * ratio).floor();
    var end = ((i + 1) * ratio).floor();
    if (end <= start) end = start + 1;
    if (end > samples.length) end = samples.length;
    var sum = 0.0;
    for (var j = start; j < end; j++) {
      sum += samples[j];
    }
    out[i] = sum / (end - start);
  }
  return out;
}

/// Wraps 16-bit PCM in a WAV container.
Uint8List wavFromPcm16(
  Uint8List pcm, {
  int sampleRate = 16000,
  int channels = 1,
}) {
  const headerSize = 44;
  final out = Uint8List(headerSize + pcm.length);
  final view = ByteData.view(out.buffer);
  void ascii(int offset, String text) {
    for (var i = 0; i < text.length; i++) {
      out[offset + i] = text.codeUnitAt(i);
    }
  }

  ascii(0, 'RIFF');
  view.setUint32(4, 36 + pcm.length, Endian.little);
  ascii(8, 'WAVE');
  ascii(12, 'fmt ');
  view.setUint32(16, 16, Endian.little);
  view.setUint16(20, 1, Endian.little);
  view.setUint16(22, channels, Endian.little);
  view.setUint32(24, sampleRate, Endian.little);
  view.setUint32(28, sampleRate * channels * 2, Endian.little);
  view.setUint16(32, channels * 2, Endian.little);
  view.setUint16(34, 16, Endian.little);
  ascii(36, 'data');
  view.setUint32(40, pcm.length, Endian.little);
  out.setRange(headerSize, headerSize + pcm.length, pcm);
  return out;
}
