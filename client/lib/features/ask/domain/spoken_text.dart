/// The part of an answer that is worth saying out loud.
///
/// The card shows the whole answer with its citations. The voice gets the
/// first sentence or two with the citations taken out: nobody wants to hear
/// "pytest-fixtures dot m d, chunk eleven, bracket three", and a long answer
/// makes the speech model slow, so the wait before any sound grows with it.
String spokenExcerpt(
  String answer, {
  int maxSentences = 2,
  int maxChars = 170,
}) {
  final pieces = _pieces(_withoutCitations(answer));
  final sentences = <String>[];
  for (final piece in pieces) {
    sentences.addAll(
      piece
          .split(RegExp(r'(?<=[.!?])\s+'))
          .map((s) => s.trim())
          .where((s) => s.isNotEmpty),
    );
  }
  if (sentences.isEmpty) return '';

  final kept = <String>[];
  var length = 0;
  for (final sentence in sentences) {
    if (kept.length >= maxSentences) break;
    final next = length + (kept.isEmpty ? 0 : 1) + sentence.length;
    if (kept.isNotEmpty && next > maxChars) break;
    kept.add(sentence);
    length = next;
  }
  final text = kept.join(' ');
  return text.length <= maxChars ? text : _cut(text, maxChars);
}

String _withoutCitations(String text) {
  var out = text;
  // "(pytest-fixtures.md, chunk 11, [3])" and "(chunk 4)".
  out = out.replaceAll(
    RegExp(
      r'\s*\([^()]*\.(?:md|txt|pdf|docx?)\b[^()]*\)',
      caseSensitive: false,
    ),
    '',
  );
  out = out.replaceAll(
    RegExp(r'\s*\((?:chunks?|sources?)\b[^()]*\)', caseSensitive: false),
    '',
  );
  // "[3]" and "[1, 2]".
  out = out.replaceAll(RegExp(r'\s*\[\d+(?:\s*[,;-]\s*\d+)*\]'), '');
  // A file name left bare, with its chunk number.
  out = out.replaceAll(
    RegExp(
      r'\b[\w-]+\.(?:md|txt|pdf)\b(?:,?\s*chunk\s*\d+)?',
      caseSensitive: false,
    ),
    '',
  );
  out = out.replaceAll(RegExp(r'\(\s*\)'), '');
  return out;
}

/// Plain lines: markdown marks removed, and a run of list items folded into
/// one comma separated piece so "scopes:" is followed by its values.
List<String> _pieces(String text) {
  final pieces = <String>[];
  final items = <String>[];

  void flushItems() {
    if (items.isEmpty) return;
    final joined = items.join(', ');
    if (pieces.isNotEmpty && pieces.last.endsWith(':')) {
      pieces[pieces.length - 1] = '${pieces.last} $joined';
    } else {
      pieces.add(joined);
    }
    items.clear();
  }

  for (final raw in text.split('\n')) {
    var line = raw.trim();
    if (line.isEmpty) continue;
    final bullet = RegExp(r'^(?:[-*\u2022]|\d+[.)])\s+').hasMatch(line);
    line = line
        .replaceFirst(RegExp(r'^(?:[-*\u2022]|\d+[.)])\s+'), '')
        .replaceFirst(RegExp(r'^#+\s*'), '')
        .replaceAll(RegExp(r'[`*]'), '')
        .replaceAll(RegExp(r'\s+([.,;:!?])'), r'$1')
        .replaceAll(RegExp(r'\s{2,}'), ' ')
        .trim();
    if (line.isEmpty) continue;
    if (bullet) {
      items.add(line.replaceFirst(RegExp(r'[.;]$'), ''));
    } else {
      flushItems();
      pieces.add(line);
    }
  }
  flushItems();
  return pieces;
}

String _cut(String text, int maxChars) {
  final head = text.substring(0, maxChars);
  final space = head.lastIndexOf(' ');
  final cut = space > maxChars ~/ 2 ? head.substring(0, space) : head;
  return '${cut.replaceFirst(RegExp(r'[\s,;:]+$'), '')}.';
}
