import 'package:flutter/material.dart';

import '../../../core/config.dart';
import '../../../core/page_body.dart';
import '../../../core/theme.dart';
import '../../../core/widgets/state_views.dart';
import '../data/agent_repository.dart';
import '../domain/agent_models.dart';
import 'proposal_card.dart';
import 'proposal_detail_screen.dart';

enum _ApprovalsState { loading, loaded, error }

/// The proposals the agent drafted. Nothing here is sent to GitHub: tapping a
/// proposal opens its detail, and only the Approve button there creates the
/// issue.
class ApprovalsScreen extends StatefulWidget {
  const ApprovalsScreen({super.key, this.repository, this.user = apiUser});

  final AgentRepository? repository;
  final String user;

  @override
  State<ApprovalsScreen> createState() => _ApprovalsScreenState();
}

class _ApprovalsScreenState extends State<ApprovalsScreen> {
  late final AgentRepository _repository =
      widget.repository ?? AgentRepository();
  final TextEditingController _goalController = TextEditingController();

  _ApprovalsState _state = _ApprovalsState.loading;
  List<AgentProposal> _proposals = const [];
  String? _error;

  bool _proposing = false;
  String _lastGoal = '';
  String? _proposeInputError;
  String? _proposeRefusal;
  String? _proposeError;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _goalController.dispose();
    super.dispose();
  }

  void _onProposeSubmit() {
    final goal = _goalController.text.trim();
    if (goal.isEmpty) {
      setState(() => _proposeInputError = 'Enter a goal first.');
      return;
    }
    FocusManager.instance.primaryFocus?.unfocus();
    _propose(goal);
  }

  Future<void> _propose(String goal) async {
    setState(() {
      _proposing = true;
      _lastGoal = goal;
      _proposeInputError = null;
      _proposeRefusal = null;
      _proposeError = null;
    });

    try {
      await _repository.propose(goal, widget.user);
      if (!mounted) return;
      _goalController.clear();
      setState(() => _proposing = false);
      await _load(quiet: true);
    } on ChatApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _proposing = false;
        if (error.statusCode == 403) {
          _proposeRefusal = error.message;
        } else {
          _proposeError = error.message;
        }
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _proposing = false;
        _proposeError = 'Something went wrong. Please try again.';
      });
    }
  }

  /// With [quiet] the list stays on screen while it refreshes, which is what
  /// happens when you come back from a detail.
  Future<void> _load({bool quiet = false}) async {
    if (!quiet) {
      setState(() {
        _state = _ApprovalsState.loading;
        _error = null;
      });
    }

    try {
      final proposals = await _repository.listProposals(widget.user);
      if (!mounted) return;
      setState(() {
        _proposals = proposals;
        _error = null;
        _state = _ApprovalsState.loaded;
      });
    } on ChatApiException catch (error) {
      _showError(error.message);
    } catch (_) {
      _showError('Something went wrong. Please try again.');
    }
  }

  void _showError(String message) {
    if (!mounted) return;
    setState(() {
      _state = _ApprovalsState.error;
      _error = message;
    });
  }

  Future<void> _open(AgentProposal proposal) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (context) => ProposalDetailScreen(
          repository: _repository,
          user: widget.user,
          proposal: proposal,
        ),
      ),
    );
    if (mounted) await _load(quiet: true);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Actions')),
      body: PageBody(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Acting as ${widget.user} on $apiBaseUrl',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: AppSpacing.md),
            TextField(
              key: const Key('goal-input'),
              controller: _goalController,
              minLines: 2,
              maxLines: 4,
              enabled: !_proposing,
              decoration: InputDecoration(
                labelText: 'Goal',
                errorText: _proposeInputError,
              ),
              onSubmitted: (_) => _onProposeSubmit(),
            ),
            const SizedBox(height: AppSpacing.sm),
            FilledButton(
              key: const Key('propose-button'),
              onPressed: _proposing ? null : _onProposeSubmit,
              child: const Text('Propose'),
            ),
            if (_proposing) ...[
              const SizedBox(height: AppSpacing.md),
              const LoadingView(
                key: Key('propose-loading-view'),
                message: 'Drafting a proposal...',
              ),
            ] else if (_proposeRefusal != null) ...[
              const SizedBox(height: AppSpacing.md),
              _ProposeRefusalCard(text: _proposeRefusal!),
            ] else if (_proposeError != null) ...[
              const SizedBox(height: AppSpacing.md),
              ErrorState(
                key: const Key('propose-error-state'),
                message: _proposeError!,
                onRetry: () => _propose(_lastGoal),
              ),
            ],
            const SizedBox(height: AppSpacing.md),
            Expanded(child: _buildBody(context)),
          ],
        ),
      ),
    );
  }

  Widget _buildBody(BuildContext context) {
    switch (_state) {
      case _ApprovalsState.loading:
        return const Center(
          child: SingleChildScrollView(
            child: LoadingView(message: 'Loading proposals...'),
          ),
        );
      case _ApprovalsState.error:
        return SingleChildScrollView(
          child: ErrorState(
            message: _error ?? 'Unknown error',
            onRetry: _load,
          ),
        );
      case _ApprovalsState.loaded:
        if (_proposals.isEmpty) {
          // Scrollable so a large text size can never overflow the column.
          return const Center(
            child: SingleChildScrollView(
              child: EmptyView(
                icon: Icons.fact_check_outlined,
                title: 'No proposals yet.',
                hint:
                    'Issues the agent drafts show up here for you to approve or reject.',
              ),
            ),
          );
        }
        return ListView.separated(
          itemCount: _proposals.length,
          separatorBuilder: (context, index) =>
              const SizedBox(height: AppSpacing.sm),
          itemBuilder: (context, index) {
            final proposal = _proposals[index];
            return ProposalCard(
              key: Key('proposal-${proposal.id}-${proposal.status.name}'),
              proposal: proposal,
              onTap: () => _open(proposal),
            );
          },
        );
    }
  }
}

/// The allow-check turned the draft away. Not an error, so it uses a muted
/// card with no retry.
class _ProposeRefusalCard extends StatelessWidget {
  const _ProposeRefusalCard({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Card(
      key: const Key('propose-refusal-card'),
      color: colors.surfaceContainerLow,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(Icons.block, color: colors.onSurfaceVariant),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Text(
                text,
                style: theme.textTheme.bodyLarge?.copyWith(
                  color: colors.onSurfaceVariant,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
