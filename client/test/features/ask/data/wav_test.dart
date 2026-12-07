import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/features/ask/data/wav.dart';

String _ascii(Uint8List bytes, int offset, int length) =>
    String.fromCharCodes(bytes.sublist(offset, offset + length));

void main() {
  group('wavFromPcm16', () {
    test('writes a 44 byte header for 16 kHz mono PCM', () {
      final pcm = Uint8List.fromList([1, 0, 2, 0, 3, 0]);
      final wav = wavFromPcm16(pcm);
      final view = ByteData.view(wav.buffer);

      expect(wav.length, 44 + pcm.length);
      expect(_ascii(wav, 0, 4), 'RIFF');
      expect(view.getUint32(4, Endian.little), 36 + pcm.length);
      expect(_ascii(wav, 8, 4), 'WAVE');
      expect(_ascii(wav, 12, 4), 'fmt ');
      expect(view.getUint32(16, Endian.little), 16);
      expect(view.getUint16(20, Endian.little), 1);
      expect(view.getUint16(22, Endian.little), 1);
      expect(view.getUint32(24, Endian.little), 16000);
      expect(view.getUint32(28, Endian.little), 32000);
      expect(view.getUint16(32, Endian.little), 2);
      expect(view.getUint16(34, Endian.little), 16);
      expect(_ascii(wav, 36, 4), 'data');
      expect(view.getUint32(40, Endian.little), pcm.length);
      expect(wav.sublist(44), pcm);
    });

    test('takes another rate when it is asked for', () {
      final wav = wavFromPcm16(Uint8List(4), sampleRate: 48000);
      final view = ByteData.view(wav.buffer);

      expect(view.getUint32(24, Endian.little), 48000);
      expect(view.getUint32(28, Endian.little), 96000);
    });
  });

  group('pcm16FromFloat', () {
    test('keeps silence at zero and pins the loud ends', () {
      final pcm = pcm16FromFloat(Float32List.fromList([0.0, 1.0, -1.0, 0.5]));
      final view = ByteData.view(pcm.buffer);

      expect(view.getInt16(0, Endian.little), 0);
      expect(view.getInt16(2, Endian.little), 32767);
      expect(view.getInt16(4, Endian.little), -32767);
      expect(view.getInt16(6, Endian.little), 16384);
    });

    test('clamps samples that overshoot', () {
      final pcm = pcm16FromFloat(Float32List.fromList([2.0, -2.0]));
      final view = ByteData.view(pcm.buffer);

      expect(view.getInt16(0, Endian.little), 32767);
      expect(view.getInt16(2, Endian.little), -32767);
    });
  });

  group('resample', () {
    test('takes 48 kHz down to 16 kHz by a third', () {
      final input = Float32List(480);
      final out = resample(input, 48000, 16000);

      expect(out.length, 160);
    });

    test('a steady tone stays steady', () {
      final input = Float32List.fromList(List<double>.filled(300, 0.25));
      final out = resample(input, 48000, 16000);

      expect(out.every((value) => (value - 0.25).abs() < 1e-6), isTrue);
    });

    test('leaves the samples alone when the rate already matches', () {
      final input = Float32List.fromList([0.1, 0.2]);

      expect(resample(input, 16000, 16000), same(input));
    });

    test('an empty clip stays empty', () {
      expect(resample(Float32List(0), 48000, 16000), isEmpty);
    });
  });
}
