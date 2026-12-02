import 'package:flutter/material.dart';

import '../../../core/theme.dart';
import '../domain/ask_models.dart';
import 'chunk_sheet.dart';

/// One chip per citation, wrapping onto more lines when the row is full.
/// Tapping a chip opens the chunk sheet for that citation.
class SourceChips extends StatelessWidget {
  const SourceChips({super.key, required this.citations});

  final List<Citation> citations;

  @override
  Widget build(BuildContext context) {
    return Wrap(
      spacing: AppSpacing.sm,
      runSpacing: AppSpacing.sm,
      children: [
        for (final citation in citations)
          _SourceChip(
            citation: citation,
            onPressed: () => showChunkSheet(context, citation),
          ),
      ],
    );
  }
}

class _SourceChip extends StatelessWidget {
  const _SourceChip({required this.citation, required this.onPressed});

  final Citation citation;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final label = '${citation.source}, chunk ${citation.chunkIndex}';
    return ActionChip(
      avatar: const Icon(Icons.description_outlined, size: 18),
      label: Text(label),
      tooltip: 'Open $label',
      // Shape, border and colors come from the chip theme. Desktop themes
      // shrink the tap target by default, so ask for the full 48 px.
      materialTapTargetSize: MaterialTapTargetSize.padded,
      onPressed: onPressed,
    );
  }
}
