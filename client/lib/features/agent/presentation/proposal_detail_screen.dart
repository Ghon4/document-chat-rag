import 'package:flutter/material.dart';

import '../../../core/page_body.dart';
import '../../../core/theme.dart';
import '../../../core/widgets/state_views.dart';
import '../data/agent_repository.dart';
import '../domain/agent_models.dart';

enum _Decision { approve, reject }

/// One proposal in full: the repo, the issue title and body, and why the agent
/// proposed it.
///
/// A pending proposal has Approve and Reject buttons, and nothing is sent until
/// one is tapped. Approve makes the server create the issue; Reject records the
/// decision and sends nothing. While a request runs the buttons are gone, so a
/// second tap cannot send a second request. A failure shows the message with a
/// Retry that repeats the same decision.
class ProposalDetailScreen extends StatefulWidget {
  const ProposalDetailScreen({
    super.key,
    required this.repository,
    required this.user,
    required this.proposal,
  });

  final AgentRepository repository;
  final String user;
  final AgentProposal proposal;

  @override
  State<ProposalDetailScreen> createState() => _ProposalDetailScreenState();
}

class _ProposalDetailScreenState extends State<ProposalDetailScreen> {
  late AgentProposal _proposal = widget.proposal;

  /// The decision being sent right now, if any.
  _Decision? _busy;

  /// The decision that last failed, so Retry repeats the same one.
  _Decision? _failed;
  String? _error;

  Future<void> _approve() => _decide(_Decision.approve);

  Future<void> _reject() => _decide(_Decision.reject);

  Future<void> _decide(_Decision decision) async {
    if (_busy != null) return;
    setState(() {
      _busy = decision;
      _error = null;
    });

    try {
      final updated = decision == _Decision.approve
          ? await widget.repository.approve(_proposal.id, widget.user)
          : await widget.repository.reject(_proposal.id, widget.user);
      if (!mounted) return;
      setState(() {
        _proposal = updated;
        _busy = null;
        _failed = null;
      });
    } on ChatApiException catch (error) {
      _showError(decision, error.message);
    } catch (_) {
      _showError(decision, 'Something went wrong. Please try again.');
    }
  }

  void _showError(_Decision decision, String message) {
    if (!mounted) return;
    setState(() {
      _busy = null;
      _failed = decision;
      _error = message;
    });
  }

  void _retry() => _failed == _Decision.reject ? _reject() : _approve();

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Proposal')),
      body: PageBody(
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _ProposalText(proposal: _proposal),
              const SizedBox(height: AppSpacing.md),
              _buildOutcome(context),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildOutcome(BuildContext context) {
    final busy = _busy;
    if (busy != null) {
      return LoadingView(
        message: busy == _Decision.approve
            ? 'Creating the issue on GitHub...'
            : 'Recording your decision...',
      );
    }
    final error = _error;
    if (error != null) {
      return ErrorState(message: error, onRetry: _retry);
    }
    switch (_proposal.status) {
      case ProposalStatus.pending:
        return _Buttons(onApprove: _approve, onReject: _reject);
      case ProposalStatus.approved:
        return const _Notice(
          key: Key('in-progress-notice'),
          icon: Icons.hourglass_top,
          message: 'This proposal is already being executed.',
        );
      case ProposalStatus.executed:
        return _Created(proposal: _proposal);
      case ProposalStatus.rejected:
        return const _Notice(
          key: Key('rejected-notice'),
          icon: Icons.block,
          message: 'Rejected. Nothing was sent to GitHub.',
        );
      case ProposalStatus.failed:
        return ErrorState(
          message: _proposal.error ?? 'The last attempt failed.',
          onRetry: _approve,
        );
    }
  }
}

class _ProposalText extends StatelessWidget {
  const _ProposalText({required this.proposal});

  final AgentProposal proposal;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurfaceVariant;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Repository',
              style: theme.textTheme.labelMedium?.copyWith(color: muted),
            ),
            Text(proposal.repo, style: theme.textTheme.bodyLarge),
            const SizedBox(height: AppSpacing.md),
            Text(
              'Issue title',
              style: theme.textTheme.labelMedium?.copyWith(color: muted),
            ),
            Text(proposal.title, style: theme.textTheme.titleMedium),
            const SizedBox(height: AppSpacing.md),
            Text(
              'Issue body',
              style: theme.textTheme.labelMedium?.copyWith(color: muted),
            ),
            Text(proposal.body, style: theme.textTheme.bodyMedium),
            const SizedBox(height: AppSpacing.md),
            Text(
              'Why the agent proposed it',
              style: theme.textTheme.labelMedium?.copyWith(color: muted),
            ),
            Text(
              proposal.rationale,
              style: theme.textTheme.bodyMedium?.copyWith(color: muted),
            ),
          ],
        ),
      ),
    );
  }
}

class _Buttons extends StatelessWidget {
  const _Buttons({required this.onApprove, required this.onReject});

  final VoidCallback onApprove;
  final VoidCallback onReject;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Expanded(
          child: OutlinedButton(
            key: const Key('reject-button'),
            onPressed: onReject,
            child: const Text('Reject'),
          ),
        ),
        const SizedBox(width: AppSpacing.md),
        Expanded(
          child: FilledButton(
            key: const Key('approve-button'),
            onPressed: onApprove,
            child: const Text('Approve'),
          ),
        ),
      ],
    );
  }
}

/// The success state: the issue was created, with its link.
class _Created extends StatelessWidget {
  const _Created({required this.proposal});

  final AgentProposal proposal;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final number = proposal.issueNumber;
    final url = proposal.issueUrl;
    return Card(
      color: colors.primaryContainer,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(Icons.check_circle_outline, color: colors.onPrimaryContainer),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    number == null ? 'Issue created' : 'Issue #$number created',
                    style: theme.textTheme.titleMedium?.copyWith(
                      color: colors.onPrimaryContainer,
                    ),
                  ),
                  if (url != null) ...[
                    const SizedBox(height: AppSpacing.xs),
                    SelectableText(
                      url,
                      key: const Key('issue-link'),
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: colors.onPrimaryContainer,
                        decoration: TextDecoration.underline,
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// A plain statement of where the proposal stands, with no buttons.
class _Notice extends StatelessWidget {
  const _Notice({super.key, required this.icon, required this.message});

  final IconData icon;
  final String message;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Card(
      color: colors.surfaceContainerHigh,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Row(
          children: [
            Icon(icon, color: colors.onSurfaceVariant),
            const SizedBox(width: AppSpacing.md),
            Expanded(child: Text(message, style: theme.textTheme.bodyLarge)),
          ],
        ),
      ),
    );
  }
}
