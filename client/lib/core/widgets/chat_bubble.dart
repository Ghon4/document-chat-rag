import 'package:flutter/material.dart';

import '../theme.dart';

const double _bubbleRadius = 20;
const double _tailRadius = 4;

/// The share of the row a bubble may take before its text wraps.
const double _maxWidthFraction = 0.8;

/// One message in the conversation.
///
/// A user bubble sits on the right in the primary color. A reply bubble sits
/// on the left on a surface color. Each has one small corner, the tail, on
/// the side it comes from. Colors and text styles come from the theme.
class ChatBubble extends StatelessWidget {
  const ChatBubble.user({super.key, required this.text}) : isUser = true;

  const ChatBubble.reply({super.key, required this.text}) : isUser = false;

  final String text;
  final bool isUser;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final background = isUser ? colors.primary : colors.surfaceContainerHigh;
    final foreground = isUser ? colors.onPrimary : colors.onSurface;
    const round = Radius.circular(_bubbleRadius);
    const tail = Radius.circular(_tailRadius);

    return LayoutBuilder(
      builder: (context, constraints) {
        return Align(
          alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
          child: ConstrainedBox(
            constraints: BoxConstraints(
              maxWidth: constraints.maxWidth * _maxWidthFraction,
            ),
            child: Container(
              key: isUser ? userBubbleKey : replyBubbleKey,
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.md,
                vertical: AppSpacing.sm + AppSpacing.xs,
              ),
              decoration: BoxDecoration(
                color: background,
                borderRadius: BorderRadius.only(
                  topLeft: round,
                  topRight: round,
                  bottomLeft: isUser ? round : tail,
                  bottomRight: isUser ? tail : round,
                ),
              ),
              child: Text(
                text,
                style: theme.textTheme.bodyLarge?.copyWith(color: foreground),
              ),
            ),
          ),
        );
      },
    );
  }
}

const Key userBubbleKey = Key('user-bubble');
const Key replyBubbleKey = Key('reply-bubble');
