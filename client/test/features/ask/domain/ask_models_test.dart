import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';

void main() {
  group('AskRequest', () {
    test('toJson sends the question and user, and k only when set', () {
      const withoutK = AskRequest(question: 'What is a fixture?', user: 'alice');
      const withK =
          AskRequest(question: 'What is a fixture?', user: 'alice', k: 3);

      expect(withoutK.toJson(), {'question': 'What is a fixture?', 'user': 'alice'});
      expect(withK.toJson(), {
        'question': 'What is a fixture?',
        'user': 'alice',
        'k': 3,
      });
    });
  });

  group('AskResponse.fromJson', () {
    test('reads a grounded answer with its citations', () {
      final response = AskResponse.fromJson({
        'answer': 'A fixture provides test data.',
        'grounded': true,
        'sources': [
          {
            'source': 'pytest-fixtures.md',
            'chunk_index': 3,
            'distance': 0.31,
            'content': 'A fixture is a function that provides test data.',
          },
          {
            'source': 'pytest-fixtures.md',
            'chunk_index': 4,
            'distance': 1,
            'content': 'Fixtures can be shared through conftest.py.',
          },
        ],
      });

      expect(response.answer, 'A fixture provides test data.');
      expect(response.grounded, isTrue);
      expect(response.sources, hasLength(2));
      expect(response.sources[0].source, 'pytest-fixtures.md');
      expect(response.sources[0].chunkIndex, 3);
      expect(response.sources[0].distance, 0.31);
      expect(
        response.sources[0].content,
        'A fixture is a function that provides test data.',
      );
      // A whole number from the server still reads as a double.
      expect(response.sources[1].distance, 1.0);
    });

    test('reads a refusal with no sources', () {
      final response = AskResponse.fromJson({
        'answer': 'I do not have that in the ingested documents.',
        'sources': <Object>[],
        'grounded': false,
      });

      expect(response.grounded, isFalse);
      expect(response.sources, isEmpty);
    });

    test('rejects a response with a missing or mistyped field', () {
      final bad = <Map<String, Object?>>[
        {'sources': <Object>[], 'grounded': true},
        {'answer': 'a', 'grounded': true},
        {'answer': 'a', 'sources': <Object>[]},
        {'answer': 'a', 'sources': 'none', 'grounded': true},
        {'answer': 'a', 'sources': <Object>[], 'grounded': 'yes'},
        {
          'answer': 'a',
          'grounded': true,
          'sources': [
            {'source': 'a.md', 'chunk_index': 1, 'distance': 0.1},
          ],
        },
      ];

      for (final json in bad) {
        expect(
          () => AskResponse.fromJson(json),
          throwsFormatException,
          reason: '$json',
        );
      }
    });
  });

  group('DocumentInfo.fromJson', () {
    test('reads a file name and its chunk count', () {
      final info = DocumentInfo.fromJson({'source': 'notes.md', 'chunks': 3});

      expect(info.source, 'notes.md');
      expect(info.chunks, 3);
    });

    test('rejects a missing or mistyped field', () {
      expect(() => DocumentInfo.fromJson({'chunks': 3}), throwsFormatException);
      expect(
        () => DocumentInfo.fromJson({'source': 'a.md', 'chunks': 'many'}),
        throwsFormatException,
      );
    });
  });

  group('AskVoiceRequest', () {
    test('carries the audio, mime and user', () {
      const request = AskVoiceRequest(audio: 'AAAA', user: 'alice');

      expect(request.toJson(), {
        'audio': 'AAAA',
        'mime': 'audio/wav',
        'user': 'alice',
      });
    });

    test('sends k only when it is set', () {
      const request = AskVoiceRequest(audio: 'AAAA', user: 'alice', k: 4);

      expect(request.toJson()['k'], 4);
    });
  });

  group('AskVoiceResponse', () {
    test('reads the transcript, the answer and the sources', () {
      final reply = AskVoiceResponse.fromJson({
        'transcript': 'What is a fixture?',
        'answer': 'A fixture provides test data.',
        'sources': [
          {
            'source': 'pytest-fixtures.md',
            'chunk_index': 3,
            'distance': 0.31,
            'content': 'A fixture is a function that provides test data.',
          },
        ],
        'grounded': true,
      });

      expect(reply.transcript, 'What is a fixture?');
      expect(reply.answer, 'A fixture provides test data.');
      expect(reply.sources.single.source, 'pytest-fixtures.md');
      expect(reply.sources.single.chunkIndex, 3);
      expect(reply.grounded, isTrue);
    });

    test('a refusal has no sources and is not grounded', () {
      final reply = AskVoiceResponse.fromJson({
        'transcript': 'What is the capital of Australia?',
        'answer': 'I do not have that in the ingested documents.',
        'sources': <Object>[],
        'grounded': false,
      });

      expect(reply.sources, isEmpty);
      expect(reply.grounded, isFalse);
    });

    test('a body without a transcript is rejected', () {
      expect(
        () => AskVoiceResponse.fromJson({
          'answer': 'A fixture provides test data.',
          'sources': <Object>[],
          'grounded': true,
        }),
        throwsFormatException,
      );
    });
  });
}
