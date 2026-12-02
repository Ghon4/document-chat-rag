import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/features/agent/data/agent_repository.dart';
import 'package:python_ai_client/features/agent/domain/agent_models.dart';
import 'package:python_ai_client/features/agent/presentation/proposal_detail_screen.dart';

import '../../../support/fake_api.dart';

const _approveKey = Key('approve-button');
const _rejectKey = Key('reject-button');
const _linkKey = Key('issue-link');

void main() {
  late Completer<AgentProposal> pendingApprove;
  late Completer<AgentProposal> pendingReject;
  late FakeApi api;

  // Built inside each test, not in setUp: a Completer made outside the widget
  // test's fake-async zone would not run the screen's continuation.
  Future<void> pumpScreen(
    WidgetTester tester, {
    AgentProposal proposal = pendingProposal,
  }) async {
    pendingApprove = Completer<AgentProposal>();
    pendingReject = Completer<AgentProposal>();
    api = FakeApi(
      onApprove: (id, user) => pendingApprove.future,
      onReject: (id, user) => pendingReject.future,
    );
    await tester.pumpWidget(
      MaterialApp(
        home: ProposalDetailScreen(
          repository: AgentRepository(api: api),
          user: 'alice',
          proposal: proposal,
        ),
      ),
    );
  }

  testWidgets('shows the repo, title and body with Approve and Reject', (tester) async {
    await pumpScreen(tester);

    expect(find.text('mghon/python-ai'), findsOneWidget);
    expect(find.text('Mention the eval report in the README'), findsOneWidget);
    expect(
      find.text('The README does not say where the eval report is.'),
      findsOneWidget,
    );
    expect(find.byKey(_approveKey), findsOneWidget);
    expect(find.byKey(_rejectKey), findsOneWidget);
    expect(api.approved, isEmpty);
    expect(api.rejected, isEmpty);
  });

  testWidgets('nothing is sent until Approve is tapped', (tester) async {
    await pumpScreen(tester);
    await tester.pump(const Duration(seconds: 5));

    expect(api.approved, isEmpty);
    expect(api.rejected, isEmpty);
  });

  testWidgets('approving shows a progress state and hides the buttons', (tester) async {
    await pumpScreen(tester);

    await tester.tap(find.byKey(_approveKey));
    await tester.pump();

    expect(api.approved, ['p1']);
    expect(find.byKey(const Key('loading-view')), findsOneWidget);
    expect(find.byKey(_approveKey), findsNothing);
    expect(find.byKey(_rejectKey), findsNothing);
  });

  testWidgets('an approved proposal shows the issue link and no buttons', (tester) async {
    await pumpScreen(tester);

    await tester.tap(find.byKey(_approveKey));
    await tester.pump();
    pendingApprove.complete(executedProposal);
    await tester.pump();

    expect(find.byKey(const Key('loading-view')), findsNothing);
    expect(find.byKey(_linkKey), findsOneWidget);
    expect(find.text(issueUrl), findsOneWidget);
    expect(find.text('Issue #9 created'), findsOneWidget);
    expect(find.byKey(_approveKey), findsNothing);
    expect(find.byKey(_rejectKey), findsNothing);
  });

  testWidgets('rejecting says nothing was sent and never approves', (tester) async {
    await pumpScreen(tester);

    await tester.tap(find.byKey(_rejectKey));
    await tester.pump();

    expect(api.rejected, ['p1']);
    expect(find.byKey(const Key('loading-view')), findsOneWidget);
    expect(find.byKey(_approveKey), findsNothing);

    pendingReject.complete(rejectedProposal);
    await tester.pump();

    expect(find.byKey(const Key('rejected-notice')), findsOneWidget);
    expect(find.text('Rejected. Nothing was sent to GitHub.'), findsOneWidget);
    expect(find.byKey(_approveKey), findsNothing);
    expect(api.approved, isEmpty);
  });

  testWidgets('a failed approval shows the error and Retry approves again', (tester) async {
    await pumpScreen(tester);

    await tester.tap(find.byKey(_approveKey));
    await tester.pump();
    pendingApprove.completeError(
      const ChatApiException('GitHub rejected the token. Check GITHUB_TOKEN.'),
    );
    await tester.pump();

    expect(find.byKey(const Key('error-state')), findsOneWidget);
    expect(find.text('GitHub rejected the token. Check GITHUB_TOKEN.'), findsOneWidget);
    expect(find.byKey(_linkKey), findsNothing);

    pendingApprove = Completer<AgentProposal>();
    await tester.tap(find.text('Retry'));
    await tester.pump();

    expect(api.approved, ['p1', 'p1']);
    expect(find.byKey(const Key('loading-view')), findsOneWidget);

    pendingApprove.complete(executedProposal);
    await tester.pump();

    expect(find.byKey(_linkKey), findsOneWidget);
    expect(find.byKey(const Key('error-state')), findsNothing);
  });

  testWidgets('a failed rejection shows the error and Retry rejects again', (tester) async {
    await pumpScreen(tester);

    await tester.tap(find.byKey(_rejectKey));
    await tester.pump();
    pendingReject.completeError(const ChatApiException('Server error (503).'));
    await tester.pump();

    expect(find.text('Server error (503).'), findsOneWidget);

    pendingReject = Completer<AgentProposal>();
    await tester.tap(find.text('Retry'));
    await tester.pump();

    expect(api.rejected, ['p1', 'p1']);
    expect(api.approved, isEmpty);
  });

  testWidgets('a conflict message from the server is shown as the error', (tester) async {
    await pumpScreen(tester);

    await tester.tap(find.byKey(_approveKey));
    await tester.pump();
    pendingApprove.completeError(
      const ChatApiException('This proposal was rejected.'),
    );
    await tester.pump();

    expect(find.text('This proposal was rejected.'), findsOneWidget);
    expect(find.byKey(_approveKey), findsNothing);
  });

  testWidgets('an executed proposal opened from the list shows its link', (tester) async {
    await pumpScreen(tester, proposal: executedProposal);

    expect(find.byKey(_linkKey), findsOneWidget);
    expect(find.text(issueUrl), findsOneWidget);
    expect(find.byKey(_approveKey), findsNothing);
    expect(find.byKey(_rejectKey), findsNothing);
  });

  testWidgets('a rejected proposal opened from the list shows the decision', (tester) async {
    await pumpScreen(tester, proposal: rejectedProposal);

    expect(find.byKey(const Key('rejected-notice')), findsOneWidget);
    expect(find.byKey(_approveKey), findsNothing);
  });

  testWidgets('a failed proposal opened from the list shows its error with Retry', (tester) async {
    await pumpScreen(tester, proposal: failedProposal);

    expect(find.byKey(const Key('error-state')), findsOneWidget);
    expect(find.text(failedProposal.error!), findsOneWidget);
    expect(find.byKey(_approveKey), findsNothing);
    expect(api.approved, isEmpty);

    await tester.tap(find.text('Retry'));
    await tester.pump();

    expect(api.approved, ['p1']);
  });

  testWidgets('no overflow on a 320 px screen with 2x text', (tester) async {
    tester.view.physicalSize = const Size(320, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    api = FakeApi();

    for (final proposal in [pendingProposal, executedProposal, failedProposal]) {
      await tester.pumpWidget(
        MaterialApp(
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context).copyWith(
              textScaler: const TextScaler.linear(2),
            ),
            child: child!,
          ),
          home: ProposalDetailScreen(
            key: ValueKey(proposal.status),
            repository: AgentRepository(api: api),
            user: 'alice',
            proposal: proposal,
          ),
        ),
      );
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('a proposal already being executed offers no buttons', (tester) async {
    await pumpScreen(
      tester,
      proposal: const AgentProposal(
        id: 'p1',
        status: ProposalStatus.approved,
        repo: 'mghon/python-ai',
        title: 'Mention the eval report in the README',
        body: 'The README does not say where the eval report is.',
        rationale: 'x',
      ),
    );

    expect(find.byKey(const Key('in-progress-notice')), findsOneWidget);
    expect(find.byKey(_approveKey), findsNothing);
    expect(find.byKey(_rejectKey), findsNothing);
  });
}
