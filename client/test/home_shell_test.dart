import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';
import 'package:python_ai_client/home_shell.dart';

import 'support/fake_api.dart';

void main() {
  testWidgets('starts on chat and reaches the ask and documents screens',
      (tester) async {
    final api = FakeApi(
      onAsk: (request) async => groundedAnswer,
      onList: (user) async => const [DocumentInfo(source: 'notes.md', chunks: 3)],
    );
    await tester.pumpWidget(MaterialApp(home: HomeShell(api: api)));

    expect(find.text('Mock chat'), findsOneWidget);
    expect(api.listed, isEmpty);

    await tester.tap(find.descendant(
      of: find.byType(NavigationBar),
      matching: find.text('Ask'),
    ));
    await tester.pumpAndSettle();

    expect(find.text('Ask a question about your documents.'), findsOneWidget);
    expect(find.text('Mock chat'), findsNothing);

    await tester.tap(find.descendant(
      of: find.byType(NavigationBar),
      matching: find.text('Documents'),
    ));
    await tester.pumpAndSettle();

    expect(find.text('notes.md'), findsOneWidget);
    expect(find.text('3 chunks'), findsOneWidget);
  });

  testWidgets('has an Actions tab that lists the proposals waiting for approval',
      (tester) async {
    final api = FakeApi(onProposals: (user) async => const [pendingProposal]);
    await tester.pumpWidget(MaterialApp(home: HomeShell(api: api)));

    expect(api.proposalsListed, isEmpty);

    await tester.tap(find.descendant(
      of: find.byType(NavigationBar),
      matching: find.text('Actions'),
    ));
    await tester.pumpAndSettle();

    expect(api.proposalsListed, hasLength(1));
    expect(find.text('Mention the eval report in the README'), findsOneWidget);
    expect(find.text('Pending'), findsOneWidget);
  });
}
