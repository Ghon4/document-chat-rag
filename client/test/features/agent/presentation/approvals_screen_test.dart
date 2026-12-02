import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/features/agent/data/agent_repository.dart';
import 'package:python_ai_client/features/agent/domain/agent_models.dart';
import 'package:python_ai_client/features/agent/presentation/approvals_screen.dart';

import '../../../support/fake_api.dart';

void main() {
  late Completer<List<AgentProposal>> pending;
  late Completer<AgentProposal> pendingApprove;
  late FakeApi api;

  // Built inside each test, not in setUp: a Completer made outside the widget
  // test's fake-async zone would not run the screen's continuation.
  Future<void> pumpScreen(WidgetTester tester) async {
    pending = Completer<List<AgentProposal>>();
    pendingApprove = Completer<AgentProposal>();
    api = FakeApi(
      onProposals: (user) => pending.future,
      onApprove: (id, user) => pendingApprove.future,
    );
    await tester.pumpWidget(
      MaterialApp(
        home: ApprovalsScreen(repository: AgentRepository(api: api), user: 'alice'),
      ),
    );
  }

  testWidgets('loads the proposals for the user and shows a loading state', (tester) async {
    await pumpScreen(tester);

    expect(api.proposalsListed, ['alice']);
    expect(find.byKey(const Key('loading-view')), findsOneWidget);
  });

  testWidgets('lists each proposal with its repo and status', (tester) async {
    await pumpScreen(tester);

    pending.complete(const [pendingProposal, executedProposal]);
    await tester.pump();

    expect(find.byKey(const Key('loading-view')), findsNothing);
    expect(find.text('Mention the eval report in the README'), findsNWidgets(2));
    expect(find.text('mghon/python-ai'), findsNWidgets(2));
    expect(find.text('Pending'), findsOneWidget);
    expect(find.text('Executed'), findsOneWidget);
  });

  testWidgets('says so when there is nothing to approve', (tester) async {
    await pumpScreen(tester);

    pending.complete(const []);
    await tester.pump();

    expect(find.text('No proposals yet.'), findsOneWidget);
    expect(find.byKey(const Key('error-state')), findsNothing);
  });

  testWidgets('shows the error with a retry that loads again', (tester) async {
    await pumpScreen(tester);

    pending.completeError(const ChatApiException('Server error (503).'));
    await tester.pump();

    expect(find.byKey(const Key('error-state')), findsOneWidget);
    expect(find.text('Server error (503).'), findsOneWidget);

    pending = Completer<List<AgentProposal>>();
    await tester.tap(find.text('Retry'));
    await tester.pump();

    expect(api.proposalsListed, ['alice', 'alice']);
    expect(find.byKey(const Key('loading-view')), findsOneWidget);

    pending.complete(const [pendingProposal]);
    await tester.pump();

    expect(find.text('Mention the eval report in the README'), findsOneWidget);
    expect(find.byKey(const Key('error-state')), findsNothing);
  });

  testWidgets('tapping a proposal shows its detail with Approve and Reject', (tester) async {
    await pumpScreen(tester);
    pending.complete(const [pendingProposal]);
    await tester.pump();

    await tester.tap(find.text('Mention the eval report in the README'));
    await tester.pumpAndSettle();

    expect(find.text('The README does not say where the eval report is.'), findsOneWidget);
    expect(find.byKey(const Key('approve-button')), findsOneWidget);
    expect(find.byKey(const Key('reject-button')), findsOneWidget);
    expect(api.approved, isEmpty);
  });

  testWidgets('going back after approving reloads the list with the link state', (tester) async {
    await pumpScreen(tester);
    pending.complete(const [pendingProposal]);
    await tester.pump();
    await tester.tap(find.text('Mention the eval report in the README'));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('approve-button')));
    await tester.pump();
    pendingApprove.complete(executedProposal);
    await tester.pump();
    expect(find.text(issueUrl), findsOneWidget);

    pending = Completer<List<AgentProposal>>();
    await tester.pageBack();
    await tester.pumpAndSettle();

    expect(api.proposalsListed, ['alice', 'alice']);

    pending.complete(const [executedProposal]);
    await tester.pumpAndSettle();

    expect(find.text('Executed'), findsOneWidget);
    expect(find.text('Pending'), findsNothing);
  });
}
