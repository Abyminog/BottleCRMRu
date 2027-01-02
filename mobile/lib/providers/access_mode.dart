import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../config/api_config.dart';
import '../services/api_service.dart';

/// Never reuse the previous server's login policy after switching origin.
final accessModeProvider = FutureProvider.autoDispose.family<bool, String>((
  ref,
  origin,
) async {
  final response = await ApiService().get(
    ApiConfig.accessMode,
    requiresAuth: false,
  );
  if (origin != ApiConfig.baseUrl) throw StateError('Server changed');
  if (response.statusCode == 404) return false; // Older community server.
  final closed = response.data?['closed_access'];
  if (!response.success || closed is! bool)
    throw StateError('Sign-in unavailable');
  return closed;
});
