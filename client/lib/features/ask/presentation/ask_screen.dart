import 'package:flutter/material.dart';

import '../../../core/config.dart';
import '../../../core/page_body.dart';
import '../../../core/theme.dart';
import '../../../core/widgets/chat_bubble.dart';
import '../../../core/widgets/state_views.dart';
import '../data/ask_repository.dart';
import '../domain/ask_models.dart';
import 'answer_card.dart';

enum _AskState { idle, loading, answer, refusal, error }

/// Ask a question and read an answer built from the user's own documents.
///
/// One request, one answer: loading, then either the answer with its
/// citations, the refusal card, or an error with a retry.
class AskScreen extends StatefulWidget {
  const AskScreen({super.key, this.repository, this.user = apiUser});

  final AskRepository? repository;
  final String user;

  @override
  State<AskScreen> createState() => _AskScreenState();
}

class _AskScreenState extends State<AskScreen> {
  late final AskRepository _repository = widget.repository ?? AskRepository();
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
      final response = await _repository.ask(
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
    if (_state == _AskState.idle) {
      return const EmptyView(
        icon: Icons.question_answer_outlined,
        title: 'Ask a question about your documents.',
        hint: 'Try something like "What is a pytest fixture?".',
      );
    }
    // Every other state starts with the question as a user bubble.
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        ChatBubble.user(text: _lastQuestion),
        const SizedBox(height: AppSpacing.md),
        _buildOutcome(),
      ],
    );
  }

  Widget _buildOutcome() {
    switch (_state) {
      case _AskState.idle:
        return const SizedBox.shrink(); // handled in _buildResult
      case _AskState.loading:
        return const LoadingView(message: 'Looking through your documents...');
      case _AskState.answer:
        return AnswerCard(response: _response!);
      case _AskState.refusal:
        return _RefusalCard(text: _response!.answer);
      case _AskState.error:
        return ErrorState(
          message: _error ?? 'Unknown error',
          onRetry: () => _ask(_lastQuestion),
        );
    }
  }
}

/// The documents do not cover the question. Not an error, so it is a muted
/// state: neutral surface, muted text and an icon, never the error colors.
class _RefusalCard extends StatelessWidget {
  const _RefusalCard({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Card(
      key: const Key('refusal-card'),
      color: colors.surfaceContainerLow,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(Icons.search_off, color: colors.onSurfaceVariant),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Text(
                text,
                style: theme.textTheme.bodyLarge?.copyWith(
                  color: colors.onSurfaceVariant,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
