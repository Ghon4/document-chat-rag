import 'package:flutter/material.dart';

import '../../../core/theme.dart';
import '../domain/agent_models.dart';

/// The word shown for each status.
String proposalStatusLabel(ProposalStatus status) {
  switch (status) {
    case ProposalStatus.pending:
      return 'Pending';
    case ProposalStatus.approved:
      return 'In progress';
    case ProposalStatus.rejected:
      return 'Rejected';
    case ProposalStatus.executed:
      return 'Executed';
    case ProposalStatus.failed:
      return 'Failed';
  }
}

/// One proposal in the list: its title, the repo it is for and its status.
/// Tapping it opens the detail with the Approve and Reject buttons.
class ProposalCard extends StatelessWidget {
  const ProposalCard({super.key, required this.proposal, required this.onTap});

  final AgentProposal proposal;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.md),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      proposal.title,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.titleMedium,
                    ),
                    const SizedBox(height: AppSpacing.xs),
                    Text(
                      proposal.repo,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: colors.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: AppSpacing.md),
              _StatusChip(status: proposal.status),
            ],
          ),
        ),
      ),
    );
  }
}

class _StatusChip extends StatelessWidget {
  const _StatusChip({required this.status});

  final ProposalStatus status;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final failed = status == ProposalStatus.failed;
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm + AppSpacing.xs,
        vertical: AppSpacing.xs,
      ),
      decoration: BoxDecoration(
        color: failed ? colors.errorContainer : colors.secondaryContainer,
        borderRadius: BorderRadius.circular(AppSpacing.md),
      ),
      child: Text(
        proposalStatusLabel(status),
        style: theme.textTheme.labelMedium?.copyWith(
          color: failed ? colors.onErrorContainer : colors.onSecondaryContainer,
        ),
      ),
    );
  }
}
