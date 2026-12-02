import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:python_ai_client/main.dart';
import 'package:python_ai_client/core/page_body.dart';
import 'package:python_ai_client/core/theme.dart';

void main() {
  testWidgets('MaterialApp uses the app theme and hides the debug banner',
      (tester) async {
    await tester.pumpWidget(const PythonAiClientApp());

    final app = tester.widget<MaterialApp>(find.byType(MaterialApp));
    expect(app.debugShowCheckedModeBanner, isFalse);
    expect(app.theme!.colorScheme, buildLightTheme().colorScheme);
    expect(app.darkTheme!.colorScheme, buildDarkTheme().colorScheme);
    expect(app.themeMode, ThemeMode.system);
  });

  test('light and dark themes are Material 3 and differ', () {
    final light = buildLightTheme();
    final dark = buildDarkTheme();

    expect(light.useMaterial3, isTrue);
    expect(dark.useMaterial3, isTrue);
    expect(light.brightness, Brightness.light);
    expect(dark.brightness, Brightness.dark);
    expect(light.colorScheme, isNot(dark.colorScheme));
  });

  test('component styles are defined once in the theme', () {
    final theme = buildLightTheme();

    expect(theme.cardTheme.elevation, 0);
    expect(theme.cardTheme.shape, isA<RoundedRectangleBorder>());
    expect(theme.inputDecorationTheme.filled, isTrue);
    expect(theme.filledButtonTheme.style, isNotNull);
    expect(theme.chipTheme.shape, isA<StadiumBorder>());
    expect(theme.appBarTheme.centerTitle, isFalse);
    expect(theme.appBarTheme.scrolledUnderElevation, 0);
    expect(theme.navigationBarTheme.indicatorShape, isA<StadiumBorder>());
    expect(theme.textTheme.titleLarge!.fontWeight, FontWeight.w600);
  });

  test('spacing scale is 4, 8, 16, 24', () {
    expect(
      [AppSpacing.xs, AppSpacing.sm, AppSpacing.md, AppSpacing.lg],
      [4.0, 8.0, 16.0, 24.0],
    );
  });

  group('PageBody', () {
    Future<void> pumpAt(WidgetTester tester, Size size) async {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: PageBody(child: SizedBox.expand(key: Key('content'))),
          ),
        ),
      );
    }

    testWidgets('caps the content at 720 and centers it on wide screens',
        (tester) async {
      await pumpAt(tester, const Size(1200, 800));

      final rect = tester.getRect(find.byKey(const Key('content')));
      expect(rect.width, 720);
      expect(rect.center.dx, 600);
    });

    testWidgets('pads the content by the medium spacing on narrow screens',
        (tester) async {
      await pumpAt(tester, const Size(400, 800));

      final rect = tester.getRect(find.byKey(const Key('content')));
      expect(rect.left, AppSpacing.md);
      expect(rect.width, 400 - 2 * AppSpacing.md);
    });
  });
}
