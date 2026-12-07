import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';

import '../../../core/config.dart';
import '../../../core/page_body.dart';
import '../../../core/theme.dart';
import '../../../core/widgets/chat_bubble.dart';
import '../../../core/widgets/state_views.dart';
import '../data/ask_repository.dart';
import '../data/voice_recorder.dart';
import '../domain/ask_models.dart';
import 'answer_card.dart';

enum _AskState { idle, loading, streaming, answer, refusal, error }

/// Ask a question and read an answer built from the user's own documents.
///
/// The answer streams in as it is written. Loading shows until the first words
/// arrive, then the text grows, and the citations appear under it once the
/// answer is finished. A question the documents do not cover ends in the
/// refusal card, and a failure ends in an error with a retry.
class AskScreen extends StatefulWidget {
  const AskScreen({
    super.key,
    this.repository,
    this.recorder,
    this.user = apiUser,
  });

  final AskRepository? repository;
  final QuestionRecorder? recorder;
  final String user;

  @override
  State<AskScreen> createState() => _AskScreenState();
}

class _AskScreenState extends State<AskScreen> {
  late final AskRepository _repository = widget.repository ?? AskRepository();
  late final QuestionRecorder _recorder = widget.recorder ?? DeviceRecorder();
  final TextEditingController _controller = TextEditingController();

  _AskState _state = _AskState.idle;
  String _lastQuestion = '';
  String? _inputError;
  StreamSubscription<AskStreamEvent>? _subscription;
  String _text = '';
  List<Citation> _sources = const [];
  String? _error;
  bool _recording = false;
  String? _transcript;

  @override
  void dispose() {
    _subscription?.cancel();
    _controller.dispose();
    _recorder.dispose();
    super.dispose();
  }

  /// Start recording, or stop and send what was recorded.
  Future<void> _onMic() async {
    if (_busy) return;
    if (_recording) {
      await _stopRecording();
      return;
    }
    if (!await _recorder.hasPermission()) {
      _showError('The microphone is not allowed. Turn it on in the device settings.');
      return;
    }
    try {
      await _recorder.start();
    } catch (_) {
      _showError('The microphone could not be started.');
      return;
    }
    if (!mounted) return;
    setState(() {
      _recording = true;
      _inputError = null;
    });
  }

  Future<void> _stopRecording() async {
    Uint8List? bytes;
    try {
      bytes = await _recorder.stop();
    } catch (_) {
      bytes = null;
    }
    if (!mounted) return;
    setState(() => _recording = false);
    if (bytes == null || bytes.isEmpty) {
      _showError('Nothing was recorded. Try again.');
      return;
    }
    await _askVoice(bytes);
  }

  /// Send the recording and show what was heard above the answer.
  Future<void> _askVoice(Uint8List bytes) async {
    setState(() {
      _state = _AskState.loading;
      _lastQuestion = '';
      _transcript = null;
      _inputError = null;
      _text = '';
      _sources = const [];
      _error = null;
    });
    try {
      final reply = await _repository.voice(
        AskVoiceRequest(audio: base64Encode(bytes), user: widget.user),
      );
      if (!mounted) return;
      setState(() {
        _transcript = reply.transcript;
        _lastQuestion = reply.transcript;
        _text = reply.answer;
        _sources = reply.sources;
        _state = reply.grounded ? _AskState.answer : _AskState.refusal;
      });
    } on ChatApiException catch (error) {
      _showError(error.message);
    }
  }

  void _onSubmit() {
    final question = _controller.text.trim();
    if (question.isEmpty) {
      setState(() => _inputError = 'Enter a question first.');
      return;
    }
    _ask(question);
  }

  void _ask(String question) {
    _subscription?.cancel();
    setState(() {
      _state = _AskState.loading;
      _lastQuestion = question;
      _inputError = null;
      _text = '';
      _sources = const [];
      _error = null;
    });

    _subscription = _repository
        .stream(AskRequest(question: question, user: widget.user))
        .listen(
          _onEvent,
          onError: (Object _) =>
              _showError('Something went wrong. Please try again.'),
        );
  }

  void _onEvent(AskStreamEvent event) {
    if (!mounted) return;
    switch (event) {
      case AskStreamDelta(:final text):
        setState(() {
          _text += text;
          _state = _AskState.streaming;
        });
      case AskStreamSources(:final sources):
        setState(() => _sources = sources);
      case AskStreamRefusal(:final answer):
        // Any words that arrived before the refusal were the start of it.
        setState(() {
          _text = answer;
          _sources = const [];
          _state = _AskState.refusal;
        });
      case AskStreamDone():
        if (_state == _AskState.streaming) {
          setState(() => _state = _AskState.answer);
        }
      case AskStreamError(:final message):
        _showError(message);
    }
  }

  void _showError(String message) {
    if (!mounted) return;
    setState(() {
      _state = _AskState.error;
      _error = message;
    });
  }

  bool get _busy =>
      _state == _AskState.loading || _state == _AskState.streaming;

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
            Row(
              children: [
                Expanded(
                  child: FilledButton(
                    onPressed: _busy ? null : _onSubmit,
                    child: const Text('Ask question'),
                  ),
                ),
                // A browser cannot record WAV, which is what the endpoint takes,
                // so the mic is not offered there until the clip is converted
                // in the page.
                if (!kIsWeb) ...[
                  const SizedBox(width: AppSpacing.sm),
                  IconButton.filledTonal(
                    key: const Key('mic-button'),
                    onPressed: _busy ? null : _onMic,
                    tooltip: _recording ? 'Stop recording' : 'Ask by voice',
                    icon: Icon(_recording ? Icons.stop : Icons.mic),
                  ),
                ],
              ],
            ),
            if (_recording) ...[
              const SizedBox(height: AppSpacing.sm),
              Text(
                'Recording. Tap the square when you are done.',
                key: const Key('recording-line'),
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ],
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
    // Every other state starts with the question as a user bubble, and a
    // spoken question also says what the model heard, above the answer.
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (_lastQuestion.isNotEmpty) ChatBubble.user(text: _lastQuestion),
        if (_transcript != null && _transcript!.isNotEmpty) ...[
          const SizedBox(height: AppSpacing.xs),
          Text(
            'Heard: $_transcript',
            key: const Key('voice-transcript'),
            style: Theme.of(context).textTheme.bodySmall,
          ),
        ],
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
      case _AskState.streaming:
      case _AskState.answer:
        return AnswerCard(
          response: AskResponse(
            answer: _text,
            sources: _sources,
            grounded: true,
          ),
        );
      case _AskState.refusal:
        return _RefusalCard(text: _text);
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
