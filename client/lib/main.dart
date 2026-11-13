import 'package:flutter/material.dart';

import 'chat_screen.dart';

void main() {
  runApp(const PythonAiClientApp());
}

class PythonAiClientApp extends StatelessWidget {
  const PythonAiClientApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'python-ai client',
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: Colors.teal),
        useMaterial3: true,
      ),
      home: const ChatScreen(),
    );
  }
}
