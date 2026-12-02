import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/core/theme.dart';
import 'package:python_ai_client/core/widgets/chat_bubble.dart';
import 'package:python_ai_client/data/chat_api.dart';
import 'package:python_ai_client/features/chat/data/chat_repository.dart';
import 'package:python_ai_client/features/chat/domain/chat_models.dart';
import 'package:python_ai_client/features/chat/presentation/chat_screen.dart';

const _userBubble = Key('user-bubble');
const _replyBubble = Key('reply-bubble');

void main() {
  group('ChatBubble', () {
    Future<void> pump(WidgetTester tester, Widget child) {
      tester.view.physicalSize = const Size(400, 800);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      return tester.pumpWidget(
        MaterialApp(
          theme: buildLightTheme(),
          home: Scaffold(
            body: Padding(
              padding: const EdgeInsets.all(AppSpacing.md),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [child],
              ),
            ),
          ),
        ),
      );
    }

    testWidgets('a user bubble sits on the right in the primary color', (
      tester,
    ) async {
      await pump(tester, const ChatBubble.user(text: 'hi'));

      final rect = tester.getRect(find.byKey(_userBubble));
      expect(rect.right, 400 - AppSpacing.md);

      final colors = buildLightTheme().colorScheme;
      final decoration =
          tester
                  .widget<DecoratedBox>(
                    find.descendant(
                      of: find.byKey(_userBubble),
                      matching: find.byType(DecoratedBox),
                    ),
                  )
                  .decoration
              as BoxDecoration;
      expect(decoration.color, colors.primary);
      expect(
        tester.widget<Text>(find.text('hi')).style?.color,
        colors.onPrimary,
      );
    });

    testWidgets('a reply bubble sits on the left on a surface color', (
      tester,
    ) async {
      await pump(tester, const ChatBubble.reply(text: 'hello'));

      final rect = tester.getRect(find.byKey(_replyBubble));
      expect(rect.left, AppSpacing.md);

      final colors = buildLightTheme().colorScheme;
      final decoration =
          tester
                  .widget<DecoratedBox>(
                    find.descendant(
                      of: find.byKey(_replyBubble),
                      matching: find.byType(DecoratedBox),
                    ),
                  )
                  .decoration
              as BoxDecoration;
      expect(decoration.color, colors.surfaceContainerHigh);
    });

    testWidgets('bubbles have rounded corners with one small tail corner', (
      tester,
    ) async {
      await pump(tester, const ChatBubble.user(text: 'hi'));
      var radius =
          (tester
                          .widget<DecoratedBox>(
                            find.descendant(
                              of: find.byKey(_userBubble),
                              matching: find.byType(DecoratedBox),
                            ),
                          )
                          .decoration
                      as BoxDecoration)
                  .borderRadius
              as BorderRadius;
      expect(radius.topLeft.x, greaterThan(AppSpacing.md));
      expect(radius.bottomRight.x, lessThan(AppSpacing.sm));

      await pump(tester, const ChatBubble.reply(text: 'hi'));
      radius =
          (tester
                          .widget<DecoratedBox>(
                            find.descendant(
                              of: find.byKey(_replyBubble),
                              matching: find.byType(DecoratedBox),
                            ),
                          )
                          .decoration
                      as BoxDecoration)
                  .borderRadius
              as BorderRadius;
      expect(radius.topRight.x, greaterThan(AppSpacing.md));
      expect(radius.bottomLeft.x, lessThan(AppSpacing.sm));
    });

    testWidgets('a long message wraps instead of filling the whole row', (
      tester,
    ) async {
      await pump(
        tester,
        ChatBubble.user(text: List.filled(60, 'word').join(' ')),
      );

      final width = tester.getSize(find.byKey(_userBubble)).width;
      const available = 400 - 2 * AppSpacing.md;
      expect(width, lessThanOrEqualTo(available * 0.8));
      expect(width, greaterThan(available * 0.5));
    });
  });

  group('ChatScreen conversation', () {
    late StreamController<ChatStreamEvent> events;
    late _FakeChatApi api;

    setUp(() {
      events = StreamController<ChatStreamEvent>();
      api = _FakeChatApi(events.stream);
    });

    tearDown(() {
      unawaited(events.close());
    });

    Future<void> send(WidgetTester tester, [String message = 'hello']) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: buildLightTheme(),
          home: ChatScreen(repository: ChatRepository(api: api)),
        ),
      );
      await tester.enterText(find.byType(TextField), message);
      await tester.tap(find.text('Send'));
      await tester.pump();
    }

    testWidgets('nothing is a bubble before the first message', (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: buildLightTheme(),
          home: ChatScreen(repository: ChatRepository(api: api)),
        ),
      );

      expect(find.byKey(_userBubble), findsNothing);
      expect(find.byKey(_replyBubble), findsNothing);
    });

    testWidgets('the sent message is a user bubble while the reply loads', (
      tester,
    ) async {
      await send(tester, 'what is up');

      expect(
        find.descendant(
          of: find.byKey(_userBubble),
          matching: find.text('what is up'),
        ),
        findsOneWidget,
      );
      expect(find.byKey(_replyBubble), findsNothing);
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
    });

    testWidgets(
      'the reply bubble is on the left, the user bubble on the right',
      (tester) async {
        await send(tester);
        events.add(const ChatStreamDelta('Hi there'));
        await tester.pump();

        final user = tester.getRect(find.byKey(_userBubble));
        final reply = tester.getRect(find.byKey(_replyBubble));
        final center = tester.getCenter(find.byType(Scaffold)).dx;

        expect(user.center.dx, greaterThan(center));
        expect(reply.center.dx, lessThan(center));
        expect(reply.top, greaterThan(user.top));
      },
    );

    testWidgets('the same reply bubble grows while text streams in', (
      tester,
    ) async {
      await send(tester);

      events.add(const ChatStreamDelta('Hel'));
      await tester.pump();
      expect(
        find.descendant(
          of: find.byKey(_replyBubble),
          matching: find.text('Hel'),
        ),
        findsOneWidget,
      );
      final shortWidth = tester.getSize(find.byKey(_replyBubble)).width;

      events.add(const ChatStreamDelta('lo there, this is a longer reply'));
      await tester.pump();
      expect(
        find.descendant(
          of: find.byKey(_replyBubble),
          matching: find.text('Hello there, this is a longer reply'),
        ),
        findsOneWidget,
      );
      expect(find.byKey(_replyBubble), findsOneWidget);
      expect(
        tester.getSize(find.byKey(_replyBubble)).width,
        greaterThan(shortWidth),
      );
      expect(find.text('Source: llm'), findsNothing);

      events.add(const ChatStreamDone('llm'));
      await tester.pump();
      expect(find.text('Source: llm'), findsOneWidget);
    });

    testWidgets('an error keeps the question and offers a working Retry', (
      tester,
    ) async {
      await send(tester);
      events.add(const ChatStreamError('Server error (500).'));
      await tester.pump();

      expect(find.byKey(_userBubble), findsOneWidget);
      expect(find.byKey(_replyBubble), findsNothing);
      expect(find.text('Server error (500).'), findsOneWidget);
      expect(find.text('Retry'), findsOneWidget);

      final second = StreamController<ChatStreamEvent>();
      addTearDown(() {
        unawaited(second.close());
      });
      api.next = second.stream;
      await tester.tap(find.text('Retry'));
      await tester.pump();
      second.add(const ChatStreamDelta('ok'));
      await tester.pump();

      expect(api.messages, ['hello', 'hello']);
      expect(find.byKey(_replyBubble), findsOneWidget);
    });

    testWidgets('a blank message shows the input error and no user bubble', (
      tester,
    ) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: buildLightTheme(),
          home: ChatScreen(repository: ChatRepository(api: api)),
        ),
      );
      await tester.tap(find.text('Send'));
      await tester.pump();

      expect(find.text('Enter a message before sending.'), findsOneWidget);
      expect(find.byKey(_userBubble), findsNothing);
      expect(api.messages, isEmpty);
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
