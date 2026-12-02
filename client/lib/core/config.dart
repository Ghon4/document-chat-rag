import 'package:flutter/foundation.dart';

/// Who the app asks and lists documents as. Override with
/// `--dart-define=API_USER=alice`; the default is the owner the ingest command
/// uses when none is given.
const apiUser = String.fromEnvironment('API_USER', defaultValue: 'public');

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
