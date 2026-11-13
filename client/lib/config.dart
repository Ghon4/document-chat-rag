import 'package:flutter/foundation.dart';

/// Base URL for the FastAPI backend.
///
/// Android emulator reaches the host machine via `10.0.2.2`.
/// Desktop, web, and iOS simulator use localhost.
String get apiBaseUrl {
  const override = String.fromEnvironment('API_BASE_URL');
  if (override.isNotEmpty) {
    return override;
  }

  if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
    return 'http://10.0.2.2:8000';
  }

  return 'http://127.0.0.1:8000';
}
