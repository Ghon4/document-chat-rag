import 'package:flutter/material.dart';

import 'theme.dart';

/// The shared body of every screen: padded, centered, capped at 720 wide so
/// it reads well on a phone, a browser and a desktop window alike.
class PageBody extends StatelessWidget {
  const PageBody({super.key, required this.child});

  static const double maxContentWidth = 720;

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: maxContentWidth),
          child: child,
        ),
      ),
    );
  }
}
