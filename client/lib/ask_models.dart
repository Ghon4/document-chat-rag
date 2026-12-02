/// Request and response types for POST /ask and GET /documents.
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
