import 'package:flutter/material.dart';

import '../../../core/theme.dart';
import '../domain/ask_models.dart';

/// Opens the stored chunk behind one citation in a bottom sheet.
///
/// The drag handle and the rounded top come from the bottom sheet theme.
void showChunkSheet(BuildContext context, Citation citation) {
  showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    builder: (context) => _ChunkSheet(citation: citation),
  );
}

/// The file name as the title, the chunk number as the subtitle, then the
/// chunk text in the readable body style.
class _ChunkSheet extends StatelessWidget {
  const _ChunkSheet({required this.citation});

  final Citation citation;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final textTheme = theme.textTheme;
    return SafeArea(
      child: SingleChildScrollView(
        key: const Key('chunk-sheet'),
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.md,
          0,
          AppSpacing.md,
          AppSpacing.lg,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(citation.source, style: textTheme.titleLarge),
            const SizedBox(height: AppSpacing.xs),
            Text(
              'Chunk ${citation.chunkIndex}',
              style: textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: AppSpacing.md),
            Text(citation.content, style: textTheme.bodyLarge),
          ],
        ),
      ),
    );
  }
}
