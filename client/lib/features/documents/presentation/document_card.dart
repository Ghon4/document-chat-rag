import 'package:flutter/material.dart';

import '../../../core/theme.dart';
import '../../ask/domain/ask_models.dart';

const double _iconTileSize = 40;
const double _iconTileRadius = 12;
const double _barHeight = 12;
const double _barRadius = 6;

/// One stored file: a document icon, the file name, and how many chunks it
/// was split into.
class DocumentCard extends StatelessWidget {
  const DocumentCard({super.key, required this.document});

  final DocumentInfo document;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final chunks = document.chunks;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Row(
          children: [
            Container(
              width: _iconTileSize,
              height: _iconTileSize,
              decoration: BoxDecoration(
                color: colors.primaryContainer,
                borderRadius: BorderRadius.circular(_iconTileRadius),
              ),
              child: Icon(
                Icons.description_outlined,
                color: colors.onPrimaryContainer,
              ),
            ),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    document.source,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.titleMedium,
                  ),
                  const SizedBox(height: AppSpacing.xs),
                  Text(
                    chunks == 1 ? '1 chunk' : '$chunks chunks',
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: colors.onSurfaceVariant,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// A grey stand-in with the shape of a [DocumentCard], shown while the list
/// loads. Static on purpose: no animation to wait for in tests.
class DocumentCardPlaceholder extends StatelessWidget {
  const DocumentCardPlaceholder({super.key});

  @override
  Widget build(BuildContext context) {
    final fill = Theme.of(context).colorScheme.surfaceContainerHighest;
    Widget bar(double widthFactor) => FractionallySizedBox(
      alignment: Alignment.centerLeft,
      widthFactor: widthFactor,
      child: Container(
        height: _barHeight,
        decoration: BoxDecoration(
          color: fill,
          borderRadius: BorderRadius.circular(_barRadius),
        ),
      ),
    );

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Row(
          children: [
            Container(
              width: _iconTileSize,
              height: _iconTileSize,
              decoration: BoxDecoration(
                color: fill,
                borderRadius: BorderRadius.circular(_iconTileRadius),
              ),
            ),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  bar(0.6),
                  const SizedBox(height: AppSpacing.sm),
                  bar(0.3),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
