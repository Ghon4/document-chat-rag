import 'package:flutter/material.dart';

import '../../../core/config.dart';
import '../../../core/page_body.dart';
import '../../../core/theme.dart';
import '../../../core/widgets/state_views.dart';
import '../../ask/domain/ask_models.dart';
import '../data/documents_repository.dart';
import 'document_card.dart';

enum _DocumentsState { loading, loaded, error }

/// The files the user has ingested, with their chunk counts.
class DocumentsScreen extends StatefulWidget {
  const DocumentsScreen({super.key, this.repository, this.user = apiUser});

  final DocumentsRepository? repository;
  final String user;

  @override
  State<DocumentsScreen> createState() => _DocumentsScreenState();
}

class _DocumentsScreenState extends State<DocumentsScreen> {
  late final DocumentsRepository _repository =
      widget.repository ?? DocumentsRepository();

  _DocumentsState _state = _DocumentsState.loading;
  List<DocumentInfo> _documents = const [];
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _state = _DocumentsState.loading;
      _error = null;
    });

    try {
      final documents = await _repository.listDocuments(widget.user);
      if (!mounted) return;
      setState(() {
        _documents = documents;
        _state = _DocumentsState.loaded;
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
      _state = _DocumentsState.error;
      _error = message;
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Documents')),
      body: PageBody(child: _buildBody(context)),
    );
  }

  Widget _buildBody(BuildContext context) {
    switch (_state) {
      case _DocumentsState.loading:
        return const _LoadingList();
      case _DocumentsState.error:
        return SingleChildScrollView(
          child: ErrorState(message: _error ?? 'Unknown error', onRetry: _load),
        );
      case _DocumentsState.loaded:
        if (_documents.isEmpty) {
          // Scrollable so a large text size can never overflow the column.
          return const Center(
            child: SingleChildScrollView(
              child: EmptyView(
                icon: Icons.folder_open_outlined,
                title: 'No documents have been ingested yet.',
                hint: 'Files you ingest show up here with their chunk counts.',
              ),
            ),
          );
        }
        return ListView.separated(
          itemCount: _documents.length,
          separatorBuilder: (context, index) =>
              const SizedBox(height: AppSpacing.sm),
          itemBuilder: (context, index) =>
              DocumentCard(document: _documents[index]),
        );
    }
  }
}

/// Placeholder cards while the list loads. Announced once, as one thing.
class _LoadingList extends StatelessWidget {
  const _LoadingList();

  static const int _placeholders = 3;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Loading documents',
      excludeSemantics: true,
      child: ListView.separated(
        key: const Key('documents-loading'),
        physics: const NeverScrollableScrollPhysics(),
        itemCount: _placeholders,
        separatorBuilder: (context, index) =>
            const SizedBox(height: AppSpacing.sm),
        itemBuilder: (context, index) => const DocumentCardPlaceholder(),
      ),
    );
  }
}
