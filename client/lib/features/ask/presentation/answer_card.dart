import 'package:flutter/material.dart';

import '../../../core/theme.dart';
import '../domain/ask_models.dart';
import 'source_chip.dart';

/// A grounded answer: the answer text, then the sources it came from.
class AnswerCard extends StatelessWidget {
  const AnswerCard({super.key, required this.response});

  final AskResponse response;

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
