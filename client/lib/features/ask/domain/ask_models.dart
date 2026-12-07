/// Request and response types for POST /ask, POST /ask/stream and GET /documents.
///
/// The `fromJson` constructors check every field and throw a
/// [FormatException] when the server sends something else, so a bad response
/// becomes an error state instead of a crash further down.
library;

/// The body of POST /ask.
class AskRequest {
  const AskRequest({required this.question, required this.user, this.k});

  final String question;
  final String user;

  /// How many chunks to retrieve. The server picks a default when null.
  final int? k;

  Map<String, Object> toJson() => {
        'question': question,
        'user': user,
        'k': ?k,
      };
}

/// One stored chunk an answer was built from.
class Citation {
  const Citation({
    required this.source,
    required this.chunkIndex,
    required this.distance,
    required this.content,
  });

  factory Citation.fromJson(Object? json) {
    final map = _asMap(json, 'citation');
    return Citation(
      source: _string(map, 'source'),
      chunkIndex: _int(map, 'chunk_index'),
      distance: _number(map, 'distance'),
      content: _string(map, 'content'),
    );
  }

  final String source;
  final int chunkIndex;
  final double distance;
  final String content;
}

/// The body of a successful POST /ask.
///
/// When [grounded] is false the answer is the fixed refusal and [sources] is
/// empty.
class AskResponse {
  const AskResponse({
    required this.answer,
    required this.sources,
    required this.grounded,
  });

  factory AskResponse.fromJson(Object? json) {
    final map = _asMap(json, 'response');
    final sources = map['sources'];
    if (sources is! List) {
      throw const FormatException('sources is not a list.');
    }
    return AskResponse(
      answer: _string(map, 'answer'),
      sources: sources.map(Citation.fromJson).toList(),
      grounded: _bool(map, 'grounded'),
    );
  }

  final String answer;
  final List<Citation> sources;
  final bool grounded;
}

/// The body of POST /ask/voice: the question as base64 WAV.
class AskVoiceRequest {
  const AskVoiceRequest({
    required this.audio,
    required this.user,
    this.k,
    this.mime = 'audio/wav',
  });

  final String audio;
  final String user;
  final int? k;
  final String mime;

  Map<String, Object> toJson() => {
        'audio': audio,
        'mime': mime,
        'user': user,
        'k': ?k,
      };
}

/// What a spoken question comes back with: what was heard, then the answer.
///
/// A refusal is a normal answer here too: [transcript] is what the model heard,
/// [grounded] is false and [sources] is empty.
class AskVoiceResponse {
  const AskVoiceResponse({
    required this.transcript,
    required this.answer,
    required this.sources,
    required this.grounded,
  });

  factory AskVoiceResponse.fromJson(Object? json) {
    final map = _asMap(json, 'voice response');
    final sources = map['sources'];
    if (sources is! List) {
      throw const FormatException('sources is not a list.');
    }
    return AskVoiceResponse(
      transcript: _string(map, 'transcript'),
      answer: _string(map, 'answer'),
      sources: sources.map(Citation.fromJson).toList(),
      grounded: _bool(map, 'grounded'),
    );
  }

  final String transcript;
  final String answer;
  final List<Citation> sources;
  final bool grounded;
}

/// One event from POST /ask/stream.
///
/// A grounded answer is deltas, then one sources event, then done. A refusal
/// is a refusal event; when the model refuses after some text already went
/// out, the refusal comes after those deltas and replaces them.
sealed class AskStreamEvent {
  const AskStreamEvent();
}

/// The next piece of the answer.
class AskStreamDelta extends AskStreamEvent {
  const AskStreamDelta(this.text);

  final String text;
}

/// The chunks the finished answer was built from, in the order they came.
class AskStreamSources extends AskStreamEvent {
  const AskStreamSources(this.sources);

  final List<Citation> sources;
}

/// The documents do not cover the question.
class AskStreamRefusal extends AskStreamEvent {
  const AskStreamRefusal(this.answer);

  final String answer;
}

/// The stream finished. Always the last event of a successful stream.
class AskStreamDone extends AskStreamEvent {
  const AskStreamDone();
}

/// The stream failed. Always the last event of a failed stream.
class AskStreamError extends AskStreamEvent {
  const AskStreamError(this.message);

  final String message;
}

/// One ingested file and how many chunks it was split into.
class DocumentInfo {
  const DocumentInfo({required this.source, required this.chunks});

  factory DocumentInfo.fromJson(Object? json) {
    final map = _asMap(json, 'document');
    return DocumentInfo(
      source: _string(map, 'source'),
      chunks: _int(map, 'chunks'),
    );
  }

  final String source;
  final int chunks;
}

/// Reads the body of GET /documents.
List<DocumentInfo> documentsFromJson(Object? json) {
  final documents = _asMap(json, 'response')['documents'];
  if (documents is! List) {
    throw const FormatException('documents is not a list.');
  }
  return documents.map(DocumentInfo.fromJson).toList();
}

Map<String, Object?> _asMap(Object? json, String what) {
  if (json is! Map<String, Object?>) {
    throw FormatException('The $what is not an object.');
  }
  return json;
}

String _string(Map<String, Object?> map, String key) {
  final value = map[key];
  if (value is! String) throw FormatException('$key is not a string.');
  return value;
}

int _int(Map<String, Object?> map, String key) {
  final value = map[key];
  if (value is! int) throw FormatException('$key is not an integer.');
  return value;
}

double _number(Map<String, Object?> map, String key) {
  final value = map[key];
  if (value is! num) throw FormatException('$key is not a number.');
  return value.toDouble();
}

bool _bool(Map<String, Object?> map, String key) {
  final value = map[key];
  if (value is! bool) throw FormatException('$key is not a boolean.');
  return value;
}
