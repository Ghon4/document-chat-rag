import 'package:flutter/material.dart';

import 'ask_screen.dart';
import 'chat_api.dart';
import 'chat_screen.dart';
import 'documents_screen.dart';

/// The three screens behind a bottom navigation bar.
///
/// Chat and Ask stay alive while hidden, so a half-read answer is still there
/// when you come back. Documents is built fresh on every visit so the list is
/// always current.
class HomeShell extends StatefulWidget {
  const HomeShell({super.key, this.api});

  final ChatApi? api;

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  late final ChatApi _api = widget.api ?? ChatApi();
  int _index = 0;

  static const _documentsIndex = 2;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: IndexedStack(
        index: _index,
        children: [
          ChatScreen(api: _api),
          AskScreen(api: _api),
          if (_index == _documentsIndex)
            DocumentsScreen(api: _api)
          else
            const SizedBox.shrink(),
        ],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (index) => setState(() => _index = index),
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.chat_bubble_outline),
            selectedIcon: Icon(Icons.chat_bubble),
            label: 'Chat',
          ),
          NavigationDestination(
            icon: Icon(Icons.question_answer_outlined),
            selectedIcon: Icon(Icons.question_answer),
            label: 'Ask',
          ),
          NavigationDestination(
            icon: Icon(Icons.folder_outlined),
            selectedIcon: Icon(Icons.folder),
            label: 'Documents',
          ),
        ],
      ),
    );
  }
}
