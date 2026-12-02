import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/core/theme.dart';
import 'package:python_ai_client/features/ask/presentation/source_chip.dart';

import '../../../support/fake_api.dart';

void main() {
  Future<void> pump(WidgetTester tester, SourceChips chips) {
    return tester.pumpWidget(
      MaterialApp(
        theme: buildLightTheme(),
        home: Scaffold(
          body: Padding(padding: const EdgeInsets.all(16), child: chips),
        ),
      ),
    );
  }

  testWidgets('renders one chip per citation, labeled file and chunk number', (
    tester,
  ) async {
    await pump(
      tester,
      const SourceChips(citations: [fixtureCitation, conftestCitation]),
    );

    expect(find.byType(ActionChip), findsNWidgets(2));
    expect(find.text('pytest-fixtures.md, chunk 3'), findsOneWidget);
    expect(find.text('pytest-fixtures.md, chunk 4'), findsOneWidget);
    expect(find.byIcon(Icons.description_outlined), findsNWidgets(2));
  });

  testWidgets('renders nothing for an empty list', (tester) async {
    await pump(tester, const SourceChips(citations: []));

    expect(find.byType(ActionChip), findsNothing);
  });

  testWidgets('every chip has a tap target of at least 48 logical pixels', (
    tester,
  ) async {
    await pump(tester, const SourceChips(citations: [fixtureCitation]));

    expect(
      tester.getSize(find.byType(ActionChip)).height,
      greaterThanOrEqualTo(48),
    );
  });

  testWidgets('chips come from the theme, not from hard-coded styling', (
    tester,
  ) async {
    await pump(tester, const SourceChips(citations: [fixtureCitation]));

    final chip = tester.widget<ActionChip>(find.byType(ActionChip));
    expect(chip.shape, isNull);
    expect(chip.backgroundColor, isNull);
    expect(chip.side, isNull);
  });

  testWidgets('chips wrap onto more lines on a narrow screen', (tester) async {
    tester.view.physicalSize = const Size(260, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await pump(
      tester,
      const SourceChips(citations: [fixtureCitation, conftestCitation]),
    );

    final first = tester.getTopLeft(find.text('pytest-fixtures.md, chunk 3'));
    final second = tester.getTopLeft(find.text('pytest-fixtures.md, chunk 4'));
    expect(second.dy, greaterThan(first.dy));
    expect(tester.takeException(), isNull);
  });

  testWidgets('tapping a chip opens the chunk sheet for that citation', (
    tester,
  ) async {
    await pump(
      tester,
      const SourceChips(citations: [fixtureCitation, conftestCitation]),
    );
    expect(find.byKey(const Key('chunk-sheet')), findsNothing);

    await tester.tap(find.text('pytest-fixtures.md, chunk 4'));
    await tester.pumpAndSettle();

    final sheet = find.byKey(const Key('chunk-sheet'));
    expect(sheet, findsOneWidget);
    expect(
      find.descendant(
        of: sheet,
        matching: find.text('Fixtures can be shared through conftest.py.'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: sheet,
        matching: find.text('A fixture is a function that provides test data.'),
      ),
      findsNothing,
    );
  });

  testWidgets(
    'the sheet has a handle, the file as title, the chunk as subtitle,'
    ' and the chunk text in the body style',
    (tester) async {
      await pump(tester, const SourceChips(citations: [fixtureCitation]));
      await tester.tap(find.byType(ActionChip));
      await tester.pumpAndSettle();

      final theme = Theme.of(
        tester.element(find.byKey(const Key('chunk-sheet'))),
      );
      // The handle comes from the bottom sheet theme, not from the call site.
      // Flutter keeps the handle widget private, so it is found by type name.
      expect(
        find.byWidgetPredicate(
          (w) => w.runtimeType.toString() == '_DragHandle',
        ),
        findsOneWidget,
      );

      final title = tester.widget<Text>(find.text('pytest-fixtures.md'));
      expect(title.style?.fontSize, theme.textTheme.titleLarge!.fontSize);
      expect(title.style?.fontWeight, FontWeight.w600);

      final subtitle = tester.widget<Text>(find.text('Chunk 3'));
      expect(subtitle.style?.fontSize, theme.textTheme.bodyMedium!.fontSize);
      expect(subtitle.style?.color, theme.colorScheme.onSurfaceVariant);

      final body = tester.widget<Text>(
        find.text('A fixture is a function that provides test data.'),
      );
      expect(body.style?.fontSize, theme.textTheme.bodyLarge!.fontSize);
      expect(body.style?.height, theme.textTheme.bodyLarge!.height);

      // Title above subtitle above body.
      final titleY = tester.getTopLeft(find.text('pytest-fixtures.md')).dy;
      final subtitleY = tester.getTopLeft(find.text('Chunk 3')).dy;
      final bodyY = tester
          .getTopLeft(
            find.text('A fixture is a function that provides test data.'),
          )
          .dy;
      expect(subtitleY, greaterThan(titleY));
      expect(bodyY, greaterThan(subtitleY));
    },
  );
}
