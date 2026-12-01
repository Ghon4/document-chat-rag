import 'package:flutter/material.dart';

import 'chat_api.dart';
import 'config.dart';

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
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'API: $apiBaseUrl',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _controller,
              minLines: 2,
              maxLines: 4,
              decoration: const InputDecoration(
                labelText: 'Message',
                border: OutlineInputBorder(),
              ),
              enabled: !_busy,
              onSubmitted: (_) => _send(),
            ),
            const SizedBox(height: 8),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Simulate server failure (?fail=true)'),
              value: _simulateFailure,
              onChanged: _busy
                  ? null
                  : (value) => setState(() => _simulateFailure = value),
            ),
            const SizedBox(height: 8),
            FilledButton(
              onPressed: _busy ? null : _send,
              child: const Text('Send'),
            ),
            const SizedBox(height: 24),
            Expanded(
              child: SingleChildScrollView(child: _buildStatus(context)),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildStatus(BuildContext context) {
    switch (_state) {
      case _ChatUiState.idle:
        return const Text('Send a message to talk to the mock API.');
      case _ChatUiState.loading:
        return const Center(child: CircularProgressIndicator());
      case _ChatUiState.streaming:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Reply', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 8),
            Text(_reply ?? ''),
          ],
        );
      case _ChatUiState.success:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Reply', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 8),
            Text(_reply ?? ''),
            const SizedBox(height: 12),
            Text(
              'Source: ${_source ?? ''}',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
        );
      case _ChatUiState.error:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              _error ?? 'Unknown error',
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
            const SizedBox(height: 12),
            OutlinedButton(
              onPressed: _send,
              child: const Text('Retry'),
            ),
          ],
        );
    }
  }
}
