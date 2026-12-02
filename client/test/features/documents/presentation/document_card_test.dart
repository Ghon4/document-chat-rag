import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/core/theme.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';
import 'package:python_ai_client/features/documents/presentation/document_card.dart';

Future<void> _pump(WidgetTester tester, Widget child) {
  return tester.pumpWidget(
    MaterialApp(
      theme: buildLightTheme(),
      home: Scaffold(body: child),
    ),
  );
}

void main() {
  group('DocumentCard', () {
    testWidgets('shows a document icon, the file name and the chunk count', (
      tester,
    ) async {
      await _pump(
        tester,
        const DocumentCard(
          document: DocumentInfo(source: 'notes.md', chunks: 3),
        ),
      );

      final card = find.byType(DocumentCard);
      expect(
        find.descendant(of: card, matching: find.byType(Card)),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: card,
          matching: find.byIcon(Icons.description_outlined),
        ),
        findsOneWidget,
      );
      expect(find.text('notes.md'), findsOneWidget);
      expect(find.text('3 chunks'), findsOneWidget);

      // The name is the title, the count sits under it.
      expect(
        tester.getTopLeft(find.text('3 chunks')).dy,
        greaterThan(tester.getTopLeft(find.text('notes.md')).dy),
      );
    });

    testWidgets('says "1 chunk" in the singular', (tester) async {
      await _pump(
        tester,
        const DocumentCard(
          document: DocumentInfo(source: 'uv-projects.md', chunks: 1),
        ),
      );

      expect(find.text('1 chunk'), findsOneWidget);
      expect(find.text('1 chunks'), findsNothing);
    });

    testWidgets('a very long file name is cut off, not overflowed', (
      tester,
    ) async {
      tester.view.physicalSize = const Size(320, 640);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);

      final name = '${List.filled(12, 'extremely-long-name').join('-')}.md';
      await _pump(
        tester,
        DocumentCard(document: DocumentInfo(source: name, chunks: 12)),
      );

      expect(tester.takeException(), isNull);
      final text = tester.widget<Text>(find.text(name));
      expect(text.overflow, TextOverflow.ellipsis);
      expect(text.maxLines, 1);
    });
  });

  group('DocumentCardPlaceholder', () {
    testWidgets('is a card-shaped stand-in with no text', (tester) async {
      await _pump(tester, const DocumentCardPlaceholder());

      expect(find.byType(Card), findsOneWidget);
      expect(find.byType(Text), findsNothing);
      expect(find.byType(CircularProgressIndicator), findsNothing);
    });
  });
}
