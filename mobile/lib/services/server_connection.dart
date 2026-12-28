import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import '../config/api_config.dart';
import '../config/server_origin.dart';
import 'token_storage.dart';

/// Each authenticated transport belongs to one origin for its entire life.
/// This also covers multipart requests and retries after a token refresh.
class ServerClient extends http.BaseClient {
  ServerClient(this.origin, this._inner);

  final String origin;
  final http.Client _inner;
  bool _closed = false;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final url = request.url;
    if (_closed ||
        url.scheme != 'https' ||
        url.userInfo.isNotEmpty ||
        url.origin != origin) {
      throw http.ClientException('Request outside the active server.');
    }
    request.followRedirects = false;
    final response = await _inner.send(request);
    if (_closed) throw http.ClientException('Server disconnected.');
    return response;
  }

  @override
  void close() {
    _closed = true;
    _inner.close();
  }
}

class ServerConnection {
  ServerConnection({http.Client Function()? client})
      : _client = client ?? http.Client.new;

  final http.Client Function() _client;
  static const _storage = FlutterSecureStorage();
  static const _key = 'selected_api_origin';

  Future<String?> savedOrigin() async {
    final value = await _storage.read(key: _key);
    return value == null ? null : serverOrigin(value);
  }

  /// Ask the anonymous DRF endpoint which methods it supports. This never
  /// submits a token, sends an email, or follows a redirect to another host.
  Future<void> _probe(String origin) async {
    final client = _client();
    try {
      final request = http.Request(
        'OPTIONS',
        Uri.parse('$origin${ApiConfig.refreshPath}'),
      )..followRedirects = false;
      request.headers['Accept'] = 'application/json';
      final response =
          await client.send(request).timeout(const Duration(seconds: 10));
      await response.stream.listen((_) {}).cancel();
      final methods =
          response.headers['allow']?.split(',').map((m) => m.trim());
      final type = response.headers['content-type']?.split(';').first.trim();
      if (response.statusCode != 200 ||
          type != 'application/json' ||
          methods?.contains('POST') != true) {
        throw const FormatException('Unexpected API response.');
      }
    } finally {
      client.close();
    }
  }

  Future<String> connect(String input) async {
    final origin = serverOrigin(input);
    if (origin == null) throw const FormatException('Invalid server address.');
    await _probe(origin);
    final previous = await savedOrigin();
    if (previous != origin) {
      // Never restore credentials that predate server selection. Write the new
      // address last so a storage failure cannot activate a half-reset session.
      await TokenStorage.clearForSwitch(previous, origin);
      final prefs = await SharedPreferences.getInstance();
      for (final key in [
        TokenStorage.accessTokenKey,
        TokenStorage.refreshTokenKey,
        'user_data',
        'organizations',
        'selected_organization',
        'tickets_filters_v1',
      ]) {
        if (prefs.containsKey(key) && !await prefs.remove(key)) {
          throw StateError('Could not clear previous session.');
        }
      }
      await _storage.write(key: _key, value: origin);
    }
    return origin;
  }
}
