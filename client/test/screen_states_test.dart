import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/core/theme.dart';
import 'package:python_ai_client/data/chat_api.dart';
import 'package:python_ai_client/features/ask/data/ask_repository.dart';
import 'package:python_ai_client/features/ask/domain/ask_models.dart';
import 'package:python_ai_client/features/ask/presentation/ask_screen.dart';
import 'package:python_ai_client/features/chat/data/chat_repository.dart';
import 'package:python_ai_client/features/chat/domain/chat_models.dart';
import 'package:python_ai_client/features/chat/presentation/chat_screen.dart';
import 'package:python_ai_client/features/documents/data/documents_repository.dart';
import 'package:python_ai_client/features/documents/presentation/document_card.dart';
import 'package:python_ai_client/features/documents/presentation/documents_screen.dart';

import 'support/fake_api.dart';

const _emptyView = Key('empty-view');
const _loadingView = Key('loading-view');
const _typing = Key('typing-indicator');
const _errorState = Key('error-state');
const _documentsLoading = Key('documents-loading');

Widget _app(Widget home, {double textScale = 1}) {
  return MaterialApp(
    theme: buildLightTheme(),
    builder: (context, child) => MediaQuery(
      data: MediaQuery.of(context)
          .copyWith(textScaler: TextScaler.linear(textScale)),
      child: child!,
    ),
    home: home,
  );
}

/// A small phone: 320 wide. Tall enough that a failure means a width or
/// text-size problem, not just a keyboard-sized squeeze.
void _useNarrowScreen(WidgetTester tester) {
  tester.view.physicalSize = const Size(320, 800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
}

void main() {
  group('Chat states', () {
    late StreamController<ChatStreamEvent> events;
    late _FakeChatApi api;

    setUp(() {
      events = StreamController<ChatStreamEvent>();
      api = _FakeChatApi(events.stream);
    });

    tearDown(() {
      unawaited(events.close());
    });

    Future<void> send(WidgetTester tester, {double textScale = 1}) async {
      await tester.pumpWidget(_app(ChatScreen(repository: ChatRepository(api: api)), textScale: textScale));
      await tester.enterText(find.byType(TextField), 'hello');
      await tester.tap(find.text('Send'));
      await tester.pump();
    }

    testWidgets('empty: a friendly line and a hint before the first message', (
      tester,
    ) async {
      await tester.pumpWidget(_app(ChatScreen(repository: ChatRepository(api: api))));

      final empty = find.byKey(_emptyView);
      expect(empty, findsOneWidget);
      expect(
        find.descendant(
          of: empty,
          matching: find.text('Send a message to talk to the mock API.'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: empty,
          matching: find.text('Try something like "Tell me a joke".'),
        ),
        findsOneWidget,
      );
      expect(find.byKey(_typing), findsNothing);
      expect(find.byKey(_errorState), findsNothing);
    });

    testWidgets('loading: a typing indicator under the sent message', (
      tester,
    ) async {
      await send(tester);

      expect(find.byKey(_emptyView), findsNothing);
      expect(find.byKey(_typing), findsOneWidget);
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      expect(
        tester.getTopLeft(find.byKey(_typing)).dy,
        greaterThan(
          tester.getBottomLeft(find.byKey(const Key('user-bubble'))).dy,
        ),
      );
    });

    testWidgets('the typing indicator gives way to the first streamed text', (
      tester,
    ) async {
      await send(tester);

      events.add(const ChatStreamDelta('Hel'));
      await tester.pump();

      expect(find.byKey(_typing), findsNothing);
      expect(find.byType(CircularProgressIndicator), findsNothing);
      expect(find.text('Hel'), findsOneWidget);
    });

    testWidgets('error: a styled card with the message and Retry', (
      tester,
    ) async {
      await send(tester);

      events.add(const ChatStreamError('Server error (500).'));
      await tester.pump();

      final error = find.byKey(_errorState);
      expect(error, findsOneWidget);
      expect(
        find.descendant(of: error, matching: find.text('Server error (500).')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: error, matching: find.text('Retry')),
        findsOneWidget,
      );
      expect(find.byKey(_typing), findsNothing);
    });

    testWidgets('error: a blank message uses the same card', (tester) async {
      await tester.pumpWidget(_app(ChatScreen(repository: ChatRepository(api: api))));
      await tester.tap(find.text('Send'));
      await tester.pump();

      expect(
        find.descendant(
          of: find.byKey(_errorState),
          matching: find.text('Enter a message before sending.'),
        ),
        findsOneWidget,
      );
      expect(api.messages, isEmpty);
    });

    testWidgets('no overflow on a 320 px screen with 2x text', (tester) async {
      _useNarrowScreen(tester);

      await tester.pumpWidget(_app(ChatScreen(repository: ChatRepository(api: api)), textScale: 2));
      expect(tester.takeException(), isNull);

      await send(tester, textScale: 2);
      expect(tester.takeException(), isNull);

      events.add(const ChatStreamError('Server error (500).'));
      await tester.pump();
      expect(tester.takeException(), isNull);
    });
  });

  group('Ask states', () {
    late Completer<AskResponse> pending;
    late FakeApi api;

    Future<void> pumpScreen(WidgetTester tester, {double textScale = 1}) {
      pending = Completer<AskResponse>();
      api = FakeApi(onAsk: (request) => pending.future);
      return tester.pumpWidget(
        _app(
          AskScreen(repository: AskRepository(api: api), user: 'alice'),
          textScale: textScale,
        ),
      );
    }

    Future<void> ask(WidgetTester tester) async {
      await tester.enterText(find.byType(TextField), 'What is a fixture?');
      await tester.tap(find.text('Ask question'));
      await tester.pump();
    }

    testWidgets('empty: a friendly line and a hint before the first question', (
      tester,
    ) async {
      await pumpScreen(tester);

      final empty = find.byKey(_emptyView);
      expect(empty, findsOneWidget);
      expect(
        find.descendant(
          of: empty,
          matching: find.text('Ask a question about your documents.'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: empty,
          matching: find.text(
            'Try something like "What scopes can a pytest fixture have?".',
          ),
        ),
        findsOneWidget,
      );
      expect(find.byKey(_loadingView), findsNothing);
    });

    testWidgets('loading: progress shows where the answer will appear', (
      tester,
    ) async {
      await pumpScreen(tester);
      await ask(tester);

      expect(find.byKey(_emptyView), findsNothing);
      final loading = find.byKey(_loadingView);
      expect(loading, findsOneWidget);
      expect(
        find.descendant(
          of: loading,
          matching: find.text('Looking through your documents...'),
        ),
        findsOneWidget,
      );
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      expect(
        tester.getTopLeft(loading).dy,
        greaterThan(
          tester.getBottomLeft(find.byKey(const Key('user-bubble'))).dy,
        ),
      );
      // The button is disabled while the request is in flight.
      expect(
        tester
            .widget<FilledButton>(
              find.widgetWithText(FilledButton, 'Ask question'),
            )
            .onPressed,
        isNull,
      );
    });

    testWidgets('error: a styled card with the message and Retry', (
      tester,
    ) async {
      await pumpScreen(tester);
      await ask(tester);

      pending.completeError(const ChatApiException('Server error (503).'));
      await tester.pump();

      final error = find.byKey(_errorState);
      expect(error, findsOneWidget);
      expect(
        find.descendant(of: error, matching: find.text('Server error (503).')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: error, matching: find.text('Retry')),
        findsOneWidget,
      );
      expect(find.byKey(_loadingView), findsNothing);
    });

    testWidgets('no overflow on a 320 px screen with 2x text', (tester) async {
      _useNarrowScreen(tester);

      await pumpScreen(tester, textScale: 2);
      expect(tester.takeException(), isNull);

      await ask(tester);
      expect(tester.takeException(), isNull);

      pending.completeError(const ChatApiException('Server error (503).'));
      await tester.pump();
      expect(tester.takeException(), isNull);
    });
  });

  group('Documents states', () {
    late Completer<List<DocumentInfo>> pending;
    late FakeApi api;

    Future<void> pumpScreen(WidgetTester tester, {double textScale = 1}) {
      pending = Completer<List<DocumentInfo>>();
      api = FakeApi(onList: (user) => pending.future);
      return tester.pumpWidget(
        _app(
          DocumentsScreen(repository: DocumentsRepository(api: api), user: 'alice'),
          textScale: textScale,
        ),
      );
    }

    testWidgets('loading: a list of placeholder cards, no spinner', (
      tester,
    ) async {
      await pumpScreen(tester);

      expect(find.byKey(_documentsLoading), findsOneWidget);
      expect(find.byType(DocumentCardPlaceholder), findsNWidgets(3));
      expect(find.byType(CircularProgressIndicator), findsNothing);
      expect(find.byKey(_emptyView), findsNothing);
      expect(find.bySemanticsLabel('Loading documents'), findsOneWidget);
    });

    testWidgets('loaded: each file is a card, and the placeholders are gone', (
      tester,
    ) async {
      await pumpScreen(tester);

      pending.complete(const [
        DocumentInfo(source: 'notes.md', chunks: 3),
        DocumentInfo(source: 'uv-projects.md', chunks: 1),
      ]);
      await tester.pump();

      expect(find.byKey(_documentsLoading), findsNothing);
      expect(find.byType(DocumentCardPlaceholder), findsNothing);
      expect(find.byType(DocumentCard), findsNWidgets(2));
      expect(find.byIcon(Icons.description_outlined), findsNWidgets(2));

      // Same gap between cards as the rest of the app's small spacing.
      final first = tester.getRect(find.byType(DocumentCard).first);
      final second = tester.getRect(find.byType(DocumentCard).last);
      expect(second.top - first.bottom, AppSpacing.sm);
    });

    testWidgets('empty: an empty state when no files are stored', (
      tester,
    ) async {
      await pumpScreen(tester);

      pending.complete(const []);
      await tester.pump();

      final empty = find.byKey(_emptyView);
      expect(empty, findsOneWidget);
      expect(
        find.descendant(
          of: empty,
          matching: find.text('No documents have been ingested yet.'),
        ),
        findsOneWidget,
      );
      expect(find.byType(DocumentCard), findsNothing);
      expect(find.byKey(_errorState), findsNothing);
    });

    testWidgets('error: a styled card with the message and Retry', (
      tester,
    ) async {
      await pumpScreen(tester);

      pending.completeError(const ChatApiException('Server error (503).'));
      await tester.pump();

      final error = find.byKey(_errorState);
      expect(error, findsOneWidget);
      expect(
        find.descendant(of: error, matching: find.text('Server error (503).')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: error, matching: find.text('Retry')),
        findsOneWidget,
      );
      expect(find.byKey(_documentsLoading), findsNothing);
    });

    testWidgets('no overflow on a 320 px screen with 2x text', (tester) async {
      _useNarrowScreen(tester);

      await pumpScreen(tester, textScale: 2);
      expect(tester.takeException(), isNull);

      pending.complete(const [
        DocumentInfo(
          source: 'a-very-long-document-name-that-keeps-going-and-going.md',
          chunks: 12,
        ),
      ]);
      await tester.pump();
      expect(tester.takeException(), isNull);
    });

    testWidgets('no overflow in the empty state either', (tester) async {
      _useNarrowScreen(tester);

      await pumpScreen(tester, textScale: 2);
      pending.complete(const []);
      await tester.pump();

      expect(find.byKey(_emptyView), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('no overflow in the error state either', (tester) async {
      _useNarrowScreen(tester);

      await pumpScreen(tester, textScale: 2);
      pending.completeError(const ChatApiException('Server error (503).'));
      await tester.pump();

      expect(find.byKey(_errorState), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });
}

class _FakeChatApi extends ChatApi {
  _FakeChatApi(this.next);

  Stream<ChatStreamEvent> next;
  final List<String> messages = [];

  @override
  Stream<ChatStreamEvent> streamMessage(String message, {bool fail = false}) {
    messages.add(message);
    return next;
  }
}
