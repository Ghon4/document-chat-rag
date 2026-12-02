import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/data/chat_api.dart';
import 'package:python_ai_client/features/chat/data/chat_repository.dart';
import 'package:python_ai_client/features/chat/domain/chat_models.dart';
import 'package:python_ai_client/features/chat/presentation/chat_screen.dart';

void main() {
  late StreamController<ChatStreamEvent> events;
  late _FakeChatApi api;

  setUp(() {
    events = StreamController<ChatStreamEvent>();
    api = _FakeChatApi(events.stream);
  });

  // Not awaited: the done event is delivered inside the widget test's fake
  // async zone, so waiting for it here would never finish.
  tearDown(() {
    unawaited(events.close());
  });

  Future<void> send(WidgetTester tester) async {
    await tester.pumpWidget(MaterialApp(home: ChatScreen(repository: ChatRepository(api: api))));
    await tester.enterText(find.byType(TextField), 'hello');
    await tester.tap(find.text('Send'));
    await tester.pump();
  }

  testWidgets('the reply grows as deltas arrive', (tester) async {
    await send(tester);
    expect(api.messages, ['hello']);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);

    events.add(const ChatStreamDelta('Hel'));
    await tester.pump();
    expect(find.text('Hel'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);

    events.add(const ChatStreamDelta('lo there'));
    await tester.pump();
    expect(find.text('Hello there'), findsOneWidget);

    events.add(const ChatStreamDone('llm'));
    await tester.pump();
    expect(find.text('Hello there'), findsOneWidget);
    expect(find.text('Source: llm'), findsOneWidget);
    expect(find.text('Retry'), findsNothing);
  });

  testWidgets('an error event shows the error state', (tester) async {
    await send(tester);

    events.add(const ChatStreamDelta('Hel'));
    await tester.pump();
    events.add(const ChatStreamError('The model dropped the stream.'));
    await tester.pump();

    expect(find.text('The model dropped the stream.'), findsOneWidget);
    expect(find.text('Retry'), findsOneWidget);
    expect(find.text('Hel'), findsNothing);
    expect(find.text('Source: llm'), findsNothing);
  });

  testWidgets('a stream that closes without done shows the error state',
      (tester) async {
    await send(tester);

    events.add(const ChatStreamDelta('Hel'));
    await tester.pump();
    unawaited(events.close());
    await tester.pump();

    expect(find.text('Retry'), findsOneWidget);
    expect(find.text('Source: llm'), findsNothing);
  });

  testWidgets('the error state can send again', (tester) async {
    await send(tester);
    events.add(const ChatStreamError('Server error (500).'));
    await tester.pump();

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
    expect(find.text('ok'), findsOneWidget);
    expect(find.text('Server error (500).'), findsNothing);
  });

  testWidgets('the fail switch is passed to the stream', (tester) async {
    await tester.pumpWidget(MaterialApp(home: ChatScreen(repository: ChatRepository(api: api))));
    await tester.tap(find.byType(Switch));
    await tester.pump();
    await tester.enterText(find.byType(TextField), 'hello');
    await tester.tap(find.text('Send'));
    await tester.pump();

    expect(api.failFlags, [true]);
  });
}

class _FakeChatApi extends ChatApi {
  _FakeChatApi(this.next);

  Stream<ChatStreamEvent> next;
  final List<String> messages = [];
  final List<bool> failFlags = [];

  @override
  Stream<ChatStreamEvent> streamMessage(String message, {bool fail = false}) {
    messages.add(message);
    failFlags.add(fail);
    return next;
  }
}
