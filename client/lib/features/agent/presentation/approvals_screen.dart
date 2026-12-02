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

  _ApprovalsState _state = _ApprovalsState.loading;
  List<AgentProposal> _proposals = const [];
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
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
      body: PageBody(child: _buildBody(context)),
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
