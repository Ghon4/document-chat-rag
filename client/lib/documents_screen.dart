import 'package:flutter/material.dart';

import 'ask_models.dart';
import 'chat_api.dart';
import 'config.dart';
import 'error_state.dart';

enum _DocumentsState { loading, loaded, error }

/// The files the user has ingested, with their chunk counts.
class DocumentsScreen extends StatefulWidget {
  const DocumentsScreen({super.key, this.api, this.user = apiUser});

  final ChatApi? api;
  final String user;

  @override
  State<DocumentsScreen> createState() => _DocumentsScreenState();
}

class _DocumentsScreenState extends State<DocumentsScreen> {
  late final ChatApi _api = widget.api ?? ChatApi();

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
      final documents = await _api.listDocuments(widget.user);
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
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: _buildBody(context),
      ),
    );
  }

  Widget _buildBody(BuildContext context) {
    switch (_state) {
      case _DocumentsState.loading:
        return const Center(child: CircularProgressIndicator());
      case _DocumentsState.error:
        return ErrorState(message: _error ?? 'Unknown error', onRetry: _load);
      case _DocumentsState.loaded:
        if (_documents.isEmpty) {
          return const Text('No documents have been ingested yet.');
        }
        return ListView(
          children: [
            for (final document in _documents)
              ListTile(
                leading: const Icon(Icons.description_outlined),
                title: Text(document.source),
                subtitle: Text(
                  document.chunks == 1 ? '1 chunk' : '${document.chunks} chunks',
                ),
              ),
          ],
        );
    }
  }
}
