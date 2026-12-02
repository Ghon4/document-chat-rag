import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/core/theme.dart';
import 'package:python_ai_client/core/widgets/state_views.dart';

Future<void> _pump(WidgetTester tester, Widget child) {
  return tester.pumpWidget(
    MaterialApp(
      theme: buildLightTheme(),
      home: Scaffold(body: child),
    ),
  );
}

void main() {
  group('LoadingView', () {
    testWidgets('shows one spinner with its caption', (tester) async {
      await _pump(tester, const LoadingView(message: 'Working on it...'));

      expect(find.byKey(const Key('loading-view')), findsOneWidget);
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      expect(find.text('Working on it...'), findsOneWidget);
    });
  });

  group('EmptyView', () {
    testWidgets('shows the icon, the title and the hint', (tester) async {
      await _pump(
        tester,
        const EmptyView(
          icon: Icons.chat_bubble_outline,
          title: 'Nothing here yet.',
          hint: 'Try asking something.',
        ),
      );

      expect(find.byKey(const Key('empty-view')), findsOneWidget);
      expect(find.byIcon(Icons.chat_bubble_outline), findsOneWidget);
      expect(find.text('Nothing here yet.'), findsOneWidget);
      expect(find.text('Try asking something.'), findsOneWidget);
      expect(find.byType(CircularProgressIndicator), findsNothing);
    });

    testWidgets('the hint is optional', (tester) async {
      await _pump(
        tester,
        const EmptyView(icon: Icons.folder_open, title: 'Nothing here yet.'),
      );

      expect(find.text('Nothing here yet.'), findsOneWidget);
    });
  });

  group('TypingIndicator', () {
    testWidgets('is a left-aligned bubble with a small spinner', (
      tester,
    ) async {
      await _pump(tester, const TypingIndicator());

      final indicator = find.byKey(const Key('typing-indicator'));
      expect(indicator, findsOneWidget);
      expect(
        find.descendant(
          of: indicator,
          matching: find.byType(CircularProgressIndicator),
        ),
        findsOneWidget,
      );
      expect(
        tester.getRect(indicator).center.dx,
        lessThan(tester.getCenter(find.byType(Scaffold)).dx),
      );
    });
  });

  group('ErrorState', () {
    testWidgets('is a card in the error colors with the message', (
      tester,
    ) async {
      await _pump(
        tester,
        ErrorState(message: 'Server error (503).', onRetry: () {}),
      );

      final colors = buildLightTheme().colorScheme;
      final state = find.byKey(const Key('error-state'));
      expect(state, findsOneWidget);

      final card = find.descendant(of: state, matching: find.byType(Card));
      expect(card, findsOneWidget);
      expect(tester.widget<Card>(card).color, colors.errorContainer);

      expect(
        find.descendant(of: state, matching: find.text('Server error (503).')),
        findsOneWidget,
      );
      expect(
        tester.widget<Text>(find.text('Server error (503).')).style?.color,
        colors.onErrorContainer,
      );

      final icon = find.descendant(of: state, matching: find.byType(Icon));
      expect(icon, findsOneWidget);
      expect(tester.widget<Icon>(icon).icon, Icons.error_outline);
      expect(tester.widget<Icon>(icon).color, colors.onErrorContainer);
    });

    testWidgets('Retry calls back', (tester) async {
      var retries = 0;
      await _pump(
        tester,
        ErrorState(message: 'Boom.', onRetry: () => retries++),
      );

      expect(find.text('Retry'), findsOneWidget);
      await tester.tap(find.text('Retry'));
      await tester.pump();

      expect(retries, 1);
    });
  });
}
