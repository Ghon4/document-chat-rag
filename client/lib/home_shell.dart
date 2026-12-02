import 'package:flutter/material.dart';

import 'data/chat_api.dart';
import 'features/ask/data/ask_repository.dart';
import 'features/ask/presentation/ask_screen.dart';
import 'features/chat/data/chat_repository.dart';
import 'features/chat/presentation/chat_screen.dart';
import 'features/documents/data/documents_repository.dart';
import 'features/documents/presentation/documents_screen.dart';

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
  late final ChatRepository _chatRepository = ChatRepository(api: _api);
  late final AskRepository _askRepository = AskRepository(api: _api);
  late final DocumentsRepository _documentsRepository = DocumentsRepository(
    api: _api,
  );
  int _index = 0;

  static const _documentsIndex = 2;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: IndexedStack(
        index: _index,
        children: [
          ChatScreen(repository: _chatRepository),
          AskScreen(repository: _askRepository),
          if (_index == _documentsIndex)
            DocumentsScreen(repository: _documentsRepository)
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
