import 'package:flutter/material.dart';

import 'ask_models.dart';
import 'chat_api.dart';
import 'config.dart';
import 'error_state.dart';
import 'page_body.dart';
import 'theme.dart';

enum _AskState { idle, loading, answer, refusal, error }

/// Ask a question and read an answer built from the user's own documents.
///
/// One request, one answer: loading, then either the answer with its
/// citations, the refusal card, or an error with a retry.
class AskScreen extends StatefulWidget {
  const AskScreen({super.key, this.api, this.user = apiUser});

  final ChatApi? api;
  final String user;

  @override
  State<AskScreen> createState() => _AskScreenState();
}

class _AskScreenState extends State<AskScreen> {
  late final ChatApi _api = widget.api ?? ChatApi();
  final TextEditingController _controller = TextEditingController();

  _AskState _state = _AskState.idle;
  String _lastQuestion = '';
  String? _inputError;
  AskResponse? _response;
  String? _error;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _onSubmit() {
    final question = _controller.text.trim();
    if (question.isEmpty) {
      setState(() => _inputError = 'Enter a question first.');
      return;
    }
    _ask(question);
  }

  Future<void> _ask(String question) async {
    setState(() {
      _state = _AskState.loading;
      _lastQuestion = question;
      _inputError = null;
      _response = null;
      _error = null;
    });

    try {
      final response = await _api.ask(
        AskRequest(question: question, user: widget.user),
      );
      if (!mounted) return;
      setState(() {
        _response = response;
        _state = response.grounded ? _AskState.answer : _AskState.refusal;
      });
    } on ChatApiException catch (error) {
      _showError(error.message);
    } catch (_) {
      _showError('Something went wrong. Please try again.');
    }
  }

  void _showError(String message) {
    if (!mounted) return;
    setState(() {
      _state = _AskState.error;
      _error = message;
    });
  }

  void _showChunk(Citation citation) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (context) => _ChunkSheet(citation: citation),
    );
  }

  bool get _busy => _state == _AskState.loading;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Ask your documents')),
      body: PageBody(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Asking as ${widget.user} on $apiBaseUrl',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: AppSpacing.md),
            TextField(
              controller: _controller,
              minLines: 2,
              maxLines: 4,
              enabled: !_busy,
              decoration: InputDecoration(
                labelText: 'Question',
                errorText: _inputError,
              ),
              onSubmitted: (_) => _onSubmit(),
            ),
            const SizedBox(height: AppSpacing.sm),
            FilledButton(
              onPressed: _busy ? null : _onSubmit,
              child: const Text('Ask question'),
            ),
            const SizedBox(height: AppSpacing.lg),
            Expanded(
              child: SingleChildScrollView(child: _buildResult(context)),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildResult(BuildContext context) {
    switch (_state) {
      case _AskState.idle:
        return Text(
          'Ask a question about your documents.',
          style: Theme.of(context).textTheme.bodyLarge,
        );
      case _AskState.loading:
        return const Center(child: CircularProgressIndicator());
      case _AskState.answer:
        return _buildAnswer(context, _response!);
      case _AskState.refusal:
        return _RefusalCard(text: _response!.answer);
      case _AskState.error:
        return ErrorState(
          message: _error ?? 'Unknown error',
          onRetry: () => _ask(_lastQuestion),
        );
    }
  }

  Widget _buildAnswer(BuildContext context, AskResponse response) {
    final textTheme = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Answer', style: textTheme.titleMedium),
        const SizedBox(height: AppSpacing.sm),
        Text(response.answer, style: textTheme.bodyLarge),
        const SizedBox(height: AppSpacing.md),
        Text('Sources', style: textTheme.titleMedium),
        for (final citation in response.sources)
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.description_outlined),
            title: Text('${citation.source}, chunk ${citation.chunkIndex}'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => _showChunk(citation),
          ),
      ],
    );
  }
}

/// The documents do not cover the question. Not an error, so it is neutral.
class _RefusalCard extends StatelessWidget {
  const _RefusalCard({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Card(
      key: const Key('refusal-card'),
      color: colors.surfaceContainerHighest,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(Icons.info_outline, color: colors.onSurfaceVariant),
            const SizedBox(width: AppSpacing.md),
            Expanded(child: Text(text, style: theme.textTheme.bodyLarge)),
          ],
        ),
      ),
    );
  }
}

/// The stored chunk behind one citation.
class _ChunkSheet extends StatelessWidget {
  const _ChunkSheet({required this.citation});

  final Citation citation;

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    return SafeArea(
      child: SingleChildScrollView(
        key: const Key('chunk-sheet'),
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.md,
          0,
          AppSpacing.md,
          AppSpacing.md,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(citation.source, style: textTheme.titleMedium),
            const SizedBox(height: AppSpacing.xs),
            Text(
              'Chunk ${citation.chunkIndex}',
              style: textTheme.bodySmall,
            ),
            const SizedBox(height: AppSpacing.md),
            Text(citation.content, style: textTheme.bodyLarge),
          ],
        ),
      ),
    );
  }
}
