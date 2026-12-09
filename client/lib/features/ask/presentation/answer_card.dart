import 'package:flutter/material.dart';

import '../../../core/theme.dart';
import '../data/server_speaker.dart';
import '../data/speaker.dart';
import '../domain/ask_models.dart';
import '../domain/spoken_text.dart';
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
            if (spokenExcerpt(response.answer).isNotEmpty)
              _SpeakButton(
                text: spokenExcerpt(response.answer),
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

enum _Phase { idle, preparing, playing }

class _SpeakButtonState extends State<_SpeakButton> {
  _Phase _phase = _Phase.idle;
  int _press = 0;

  @override
  void dispose() {
    if (_phase != _Phase.idle) widget.speaker.stop();
    super.dispose();
  }

  void _set(_Phase phase) {
    if (mounted) setState(() => _phase = phase);
  }

  Future<void> _toggle() async {
    if (_phase != _Phase.idle) {
      _press += 1;
      await widget.speaker.stop();
      _set(_Phase.idle);
      return;
    }
    final press = ++_press;
    _set(_Phase.preparing);
    try {
      await widget.speaker.speak(
        widget.text,
        onStarted: () {
          if (press == _press) _set(_Phase.playing);
        },
      );
    } finally {
      if (press == _press) _set(_Phase.idle);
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
        icon: switch (_phase) {
          _Phase.idle => const Icon(Icons.volume_up_outlined),
          _Phase.preparing => const SizedBox(
            key: Key('speak-preparing'),
            width: 18,
            height: 18,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          _Phase.playing => const Icon(Icons.stop_circle_outlined),
        },
        label: Text(switch (_phase) {
          _Phase.idle => 'Speak',
          _Phase.preparing => 'Preparing',
          _Phase.playing => 'Stop',
        }),
        // Preparing can still be cancelled by pressing again.
      ),
    );
  }
}
