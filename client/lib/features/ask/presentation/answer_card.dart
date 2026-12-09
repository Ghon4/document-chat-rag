import 'package:flutter/material.dart';

import '../../../core/theme.dart';
import '../data/server_speaker.dart';
import '../data/speaker.dart';
import '../domain/ask_models.dart';
import 'source_chip.dart';

/// A grounded answer: the answer text, then the sources it came from.
class AnswerCard extends StatelessWidget {
  const AnswerCard({super.key, required this.response, this.speaker});

  final AskResponse response;

  /// Given by a test. The card uses the speech model otherwise, with the
  /// device voice behind it.
  final Speaker? speaker;

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    return Card(
      key: const Key('answer-card'),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(response.answer, style: textTheme.bodyLarge),
            if (response.answer.trim().isNotEmpty)
              _SpeakButton(
                text: response.answer,
                speaker: speaker ?? ServerSpeaker(),
              ),
            if (response.sources.isNotEmpty) ...[
              const SizedBox(height: AppSpacing.md),
              const Divider(height: 1),
              const SizedBox(height: AppSpacing.md),
              Text('Sources', style: textTheme.titleSmall),
              const SizedBox(height: AppSpacing.sm),
              SourceChips(citations: response.sources),
            ],
          ],
        ),
      ),
    );
  }
}

/// Reads the answer out loud, and stops it. Hidden where the device has no
/// voice to give.
class _SpeakButton extends StatefulWidget {
  const _SpeakButton({required this.text, required this.speaker});

  final String text;
  final Speaker speaker;

  @override
  State<_SpeakButton> createState() => _SpeakButtonState();
}

class _SpeakButtonState extends State<_SpeakButton> {
  bool _speaking = false;

  @override
  void dispose() {
    if (_speaking) widget.speaker.stop();
    super.dispose();
  }

  Future<void> _toggle() async {
    if (_speaking) {
      await widget.speaker.stop();
      if (mounted) setState(() => _speaking = false);
      return;
    }
    setState(() => _speaking = true);
    try {
      await widget.speaker.speak(widget.text);
    } finally {
      if (mounted) setState(() => _speaking = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.speaker.supported) return const SizedBox.shrink();
    return Align(
      alignment: Alignment.centerLeft,
      child: TextButton.icon(
        key: const Key('speak-answer'),
        onPressed: _toggle,
        icon: Icon(
          _speaking ? Icons.stop_circle_outlined : Icons.volume_up_outlined,
        ),
        label: Text(_speaking ? 'Stop' : 'Speak'),
      ),
    );
  }
}
