import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';
import 'package:python_ai_client/features/documents/data/documents_repository.dart';
import 'package:python_ai_client/features/documents/presentation/documents_screen.dart';

import '../../../support/fake_api.dart';

void main() {
  late Completer<List<DocumentInfo>> pending;
  late FakeApi api;

  // Built inside each test, not in setUp: a Completer made outside the widget
  // test's fake-async zone would not run the screen's continuation.
  Future<void> pumpScreen(WidgetTester tester) async {
    pending = Completer<List<DocumentInfo>>();
    api = FakeApi(onList: (user) => pending.future);
    await tester.pumpWidget(
      MaterialApp(
        home: DocumentsScreen(repository: DocumentsRepository(api: api), user: 'alice'),
      ),
    );
  }

  testWidgets(
    'loads the documents for the user and shows placeholders meanwhile',
    (tester) async {
      await pumpScreen(tester);

      expect(api.listed, ['alice']);
      expect(find.byKey(const Key('documents-loading')), findsOneWidget);
    },
  );

  testWidgets('lists each file with its chunk count', (tester) async {
    await pumpScreen(tester);

    pending.complete(const [
      DocumentInfo(source: 'notes.md', chunks: 3),
      DocumentInfo(source: 'uv-projects.md', chunks: 1),
    ]);
    await tester.pump();

    expect(find.byKey(const Key('documents-loading')), findsNothing);
    expect(find.text('notes.md'), findsOneWidget);
    expect(find.text('3 chunks'), findsOneWidget);
    expect(find.text('uv-projects.md'), findsOneWidget);
    expect(find.text('1 chunk'), findsOneWidget);
  });

  testWidgets('says so when the user has no documents', (tester) async {
    await pumpScreen(tester);

    pending.complete(const []);
    await tester.pump();

    expect(find.text('No documents have been ingested yet.'), findsOneWidget);
    expect(find.byKey(const Key('error-state')), findsNothing);
  });

  testWidgets('shows the error with a retry that loads again', (tester) async {
    await pumpScreen(tester);

    pending.completeError(const ChatApiException('Server error (503).'));
    await tester.pump();

    expect(find.byKey(const Key('error-state')), findsOneWidget);
    expect(find.text('Server error (503).'), findsOneWidget);

    pending = Completer<List<DocumentInfo>>();
    await tester.tap(find.text('Retry'));
    await tester.pump();

    expect(api.listed, ['alice', 'alice']);
    expect(find.byKey(const Key('documents-loading')), findsOneWidget);

    pending.complete(const [DocumentInfo(source: 'notes.md', chunks: 2)]);
    await tester.pump();

    expect(find.text('notes.md'), findsOneWidget);
    expect(find.byKey(const Key('error-state')), findsNothing);
  });
}
