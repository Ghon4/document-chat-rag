import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/features/ask/domain/spoken_text.dart';

void main() {
  test('drops a parenthesised file and chunk citation', () {
    expect(
      spokenExcerpt(
        'The possible values are function, class, module, package, or '
        'session (pytest-fixtures.md, chunk 17, [3]).',
      ),
      'The possible values are function, class, module, package, or session.',
    );
  });

  test('drops bare bracket numbers and chunk notes', () {
    final spoken = spokenExcerpt(
      'Use a fixture [1][2, 3]. It is shared (chunk 4).',
    );
    expect(spoken, 'Use a fixture. It is shared.');
    expect(spoken, isNot(contains('[')));
    expect(spoken, isNot(contains('chunk')));
  });

  test('keeps only the first two sentences', () {
    expect(
      spokenExcerpt('One is here. Two is here. Three is here. Four is here.'),
      'One is here. Two is here.',
    );
  });

  test('stops at the character limit, never mid first sentence', () {
    final long = 'word ' * 80;
    final spoken = spokenExcerpt(long, maxChars: 60);
    expect(spoken.length, lessThanOrEqualTo(61));
    expect(spoken.endsWith('.'), isTrue);
  });

  test('a second sentence that would run long is left out', () {
    final spoken = spokenExcerpt('Short first. ${'x' * 200}.', maxChars: 100);
    expect(spoken, 'Short first.');
  });

  test('folds a list under its lead line and removes markdown', () {
    final spoken = spokenExcerpt(
      'A fixture can have these scopes:\n'
      '- `function` (the default) (pytest-fixtures.md, chunk 11, [3])\n'
      '- `class` (pytest-fixtures.md, chunk 11, [3])\n'
      '- `session` (pytest-fixtures.md, chunk 11, [3])',
    );
    expect(
      spoken,
      'A fixture can have these scopes: function (the default), class, session',
    );
  });

  test('plain text and empty text pass through', () {
    expect(spokenExcerpt('Just this.'), 'Just this.');
    expect(spokenExcerpt('   '), '');
    expect(spokenExcerpt('(a.md, chunk 1)'), '');
  });
}
