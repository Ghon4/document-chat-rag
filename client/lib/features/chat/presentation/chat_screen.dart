import 'package:flutter/material.dart';

import '../../../core/config.dart';
import '../../../core/page_body.dart';
import '../../../core/theme.dart';
import '../../../core/widgets/chat_bubble.dart';
import '../../../core/widgets/state_views.dart';
import '../data/chat_repository.dart';
import '../domain/chat_models.dart';

enum _ChatUiState { idle, loading, streaming, success, error }

class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key, this.repository});

  final ChatRepository? repository;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  late final ChatRepository _repository = widget.repository ?? ChatRepository();
  final TextEditingController _controller = TextEditingController();

  final ScrollController _scroll = ScrollController();

  _ChatUiState _state = _ChatUiState.idle;

  /// Presentation only: the message shown as the user bubble.
  String? _sentMessage;
  String? _reply;
  String? _source;
  String? _error;
  bool _simulateFailure = false;

  @override
  void dispose() {
    _controller.dispose();
    _scroll.dispose();
    super.dispose();
  }

  /// Keeps the newest streamed text in view once the bubble outgrows the area.
  void _scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_scroll.hasClients) return;
      _scroll.jumpTo(_scroll.position.maxScrollExtent);
    });
  }

  Future<void> _send() async {
    final message = _controller.text.trim();
    if (message.isEmpty) {
      setState(() {
        _state = _ChatUiState.error;
        _error = 'Enter a message before sending.';
        _sentMessage = null;
        _reply = null;
        _source = null;
      });
      return;
    }

    setState(() {
      _state = _ChatUiState.loading;
      _error = null;
      _sentMessage = message;
      _reply = null;
      _source = null;
    });

    var finished = false;
    try {
      await for (final event in _repository.streamMessage(
        message,
        fail: _simulateFailure,
      )) {
        if (!mounted) return;
        switch (event) {
          case ChatStreamDelta(:final text):
            setState(() {
              _state = _ChatUiState.streaming;
              _reply = (_reply ?? '') + text;
            });
            _scrollToEnd();
          case ChatStreamDone(:final source):
            finished = true;
            setState(() {
              _state = _ChatUiState.success;
              _source = source;
            });
          case ChatStreamError(:final message):
            _showError(message);
            return;
        }
      }
    } on ChatApiException catch (error) {
      _showError(error.message);
      return;
    } catch (_) {
      _showError('Something went wrong. Please try again.');
      return;
    }

    if (!finished) {
      _showError('The reply ended before it was finished.');
    }
  }

  void _showError(String message) {
    if (!mounted) return;
    setState(() {
      _state = _ChatUiState.error;
      _error = message;
      _reply = null;
      _source = null;
    });
  }

  bool get _busy =>
      _state == _ChatUiState.loading || _state == _ChatUiState.streaming;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Mock chat')),
      body: PageBody(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'API: $apiBaseUrl',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: AppSpacing.md),
            Expanded(
              child: SingleChildScrollView(
                controller: _scroll,
                child: _buildConversation(context),
              ),
            ),
            const SizedBox(height: AppSpacing.md),
            TextField(
              controller: _controller,
              minLines: 2,
              maxLines: 4,
              decoration: const InputDecoration(labelText: 'Message'),
              enabled: !_busy,
              onSubmitted: (_) => _send(),
            ),
            const SizedBox(height: AppSpacing.sm),
            _buildControls(context),
          ],
        ),
      ),
    );
  }

  /// The failure switch and the Send button. Side by side normally; stacked
  /// when the user's text size is large, so the switch label keeps a readable
  /// width instead of wrapping into a tall, narrow column.
  Widget _buildControls(BuildContext context) {
    final failSwitch = SwitchListTile(
      contentPadding: EdgeInsets.zero,
      title: const Text('Simulate server failure (?fail=true)'),
      value: _simulateFailure,
      onChanged: _busy
          ? null
          : (value) => setState(() => _simulateFailure = value),
    );
    final sendButton = FilledButton(
      onPressed: _busy ? null : _send,
      child: const Text('Send'),
    );

    final largeText = MediaQuery.textScalerOf(context).scale(1) > 1.3;
    if (largeText) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [failSwitch, sendButton],
      );
    }
    return Row(
      children: [
        Expanded(child: failSwitch),
        const SizedBox(width: AppSpacing.md),
        sendButton,
      ],
    );
  }

  /// The conversation: the sent message as a user bubble, then whatever the
  /// current state puts under it.
  Widget _buildConversation(BuildContext context) {
    if (_state == _ChatUiState.idle) {
      return const EmptyView(
        icon: Icons.chat_bubble_outline,
        title: 'Send a message to talk to the mock API.',
        hint: 'Try something like "Tell me a joke".',
      );
    }
    final sent = _sentMessage;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (sent != null) ...[
          ChatBubble.user(text: sent),
          const SizedBox(height: AppSpacing.md),
        ],
        _buildStatus(context),
      ],
    );
  }

  Widget _buildStatus(BuildContext context) {
    final theme = Theme.of(context);
    final textTheme = theme.textTheme;
    switch (_state) {
      case _ChatUiState.idle:
        return const SizedBox.shrink(); // handled in _buildConversation
      case _ChatUiState.loading:
        return const TypingIndicator();
      case _ChatUiState.streaming:
        return ChatBubble.reply(text: _reply ?? '');
      case _ChatUiState.success:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            ChatBubble.reply(text: _reply ?? ''),
            const SizedBox(height: AppSpacing.xs),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
              child: Text(
                'Source: ${_source ?? ''}',
                style: textTheme.bodySmall?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
            ),
          ],
        );
      case _ChatUiState.error:
        return ErrorState(message: _error ?? 'Unknown error', onRetry: _send);
    }
  }
}
