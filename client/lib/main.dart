import 'package:flutter/material.dart';

import 'home_shell.dart';
import 'core/theme.dart';

void main() {
  runApp(const PythonAiClientApp());
}

class PythonAiClientApp extends StatelessWidget {
  const PythonAiClientApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'python-ai client',
      debugShowCheckedModeBanner: false,
      theme: buildLightTheme(),
      darkTheme: buildDarkTheme(),
      themeMode: ThemeMode.system,
      home: const HomeShell(),
    );
  }
}
