import 'package:flutter/material.dart';

import 'chat_api.dart';
import 'config.dart';
import 'page_body.dart';
import 'theme.dart';

enum _ChatUiState { idle, loading, streaming, success, error }

class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key, this.api});

  final ChatApi? api;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  late final ChatApi _api = widget.api ?? ChatApi();
  final TextEditingController _controller = TextEditingController();

  _ChatUiState _state = _ChatUiState.idle;
  String? _reply;
  String? _source;
  String? _error;
  bool _simulateFailure = false;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final message = _controller.text.trim();
    if (message.isEmpty) {
      setState(() {
        _state = _ChatUiState.error;
        _error = 'Enter a message before sending.';
        _reply = null;
        _source = null;
      });
      return;
    }

    setState(() {
      _state = _ChatUiState.loading;
      _error = null;
      _reply = null;
      _source = null;
    });

    var finished = false;
    try {
      await for (final event in _api.streamMessage(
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
            TextField(
              controller: _controller,
              minLines: 2,
              maxLines: 4,
              decoration: const InputDecoration(labelText: 'Message'),
              enabled: !_busy,
              onSubmitted: (_) => _send(),
            ),
            const SizedBox(height: AppSpacing.sm),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Simulate server failure (?fail=true)'),
              value: _simulateFailure,
              onChanged: _busy
                  ? null
                  : (value) => setState(() => _simulateFailure = value),
            ),
            const SizedBox(height: AppSpacing.sm),
            FilledButton(
              onPressed: _busy ? null : _send,
              child: const Text('Send'),
            ),
            const SizedBox(height: AppSpacing.lg),
            Expanded(
              child: SingleChildScrollView(child: _buildStatus(context)),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildStatus(BuildContext context) {
    final theme = Theme.of(context);
    final textTheme = theme.textTheme;
    switch (_state) {
      case _ChatUiState.idle:
        return Text(
          'Send a message to talk to the mock API.',
          style: textTheme.bodyLarge,
        );
      case _ChatUiState.loading:
        return const Center(child: CircularProgressIndicator());
      case _ChatUiState.streaming:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Reply', style: textTheme.titleMedium),
            const SizedBox(height: AppSpacing.sm),
            Text(_reply ?? '', style: textTheme.bodyLarge),
          ],
        );
      case _ChatUiState.success:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Reply', style: textTheme.titleMedium),
            const SizedBox(height: AppSpacing.sm),
            Text(_reply ?? '', style: textTheme.bodyLarge),
            const SizedBox(height: AppSpacing.md),
            Text('Source: ${_source ?? ''}', style: textTheme.bodySmall),
          ],
        );
      case _ChatUiState.error:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              _error ?? 'Unknown error',
              style: textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.error,
              ),
            ),
            const SizedBox(height: AppSpacing.md),
            OutlinedButton(
              onPressed: _send,
              child: const Text('Retry'),
            ),
          ],
        );
    }
  }
}
