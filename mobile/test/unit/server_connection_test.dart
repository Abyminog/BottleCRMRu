import 'dart:async';

import 'package:bottle_crm/config/api_config.dart';
import 'package:bottle_crm/services/api_service.dart';
import 'package:bottle_crm/services/auth_service.dart';
import 'package:bottle_crm/services/server_connection.dart';
import 'package:bottle_crm/services/token_storage.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const first = 'https://one.example.com';
  const next = 'https://two.example.com';
  const headers = {
    'allow': 'POST, OPTIONS',
    'content-type': 'application/json'
  };
  late ServerConnection connection;
  late List<http.Request> probes;

  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
    probes = [];
    connection = ServerConnection(
      client: () => MockClient((request) async {
        probes.add(request);
        return http.Response('{}', 200, headers: headers);
      }),
    );
  });

  test('only a successful anonymous check persists the origin', () async {
    expect(await connection.savedOrigin(), isNull);
    await expectLater(
        connection.connect('http://one.example.com'), throwsFormatException);
    expect(probes, isEmpty);
    expect(await connection.connect('$first/'), first);
    expect(await ServerConnection().savedOrigin(), first);
    final request = probes.single;
    expect(request.method, 'OPTIONS');
    expect(request.url.toString(), '$first/api/auth/refresh-token/');
    expect(request.body, isEmpty);
    expect(request.followRedirects, isFalse);
    expect(request.headers['Authorization'], isNull);
    expect(request.headers['X-Organization-ID'], isNull);
  });

  test(
      'reject redirects, HTML and network failures without saving a new address',
      () async {
    await connection.connect(first);
    for (final response in [
      http.Response('{}', 302, headers: {...headers, 'location': first}),
      http.Response('{}', 403, headers: headers),
      http.Response('<html></html>', 200),
      http.Response('{}', 200, headers: {'content-type': 'application/json'}),
    ]) {
      final failed =
          ServerConnection(client: () => MockClient((_) async => response));
      await expectLater(failed.connect(next), throwsFormatException);
    }
    final offline = ServerConnection(
      client: () =>
          MockClient((_) async => throw http.ClientException('offline')),
    );
    await expectLater(
        offline.connect(next), throwsA(isA<http.ClientException>()));
    expect(await connection.savedOrigin(), first);
  });

  test(
      'only the same server can resume a session and switching clears old data',
      () async {
    await connection.connect(first);
    final old = TokenStorage(origin: first);
    final fresh = TokenStorage(origin: next);
    await old.write(access: 'old', refresh: 'rotate');
    expect((await fresh.read()).refresh, isNull);
    await connection.connect(first);
    expect((await old.read()).refresh, 'rotate');
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('selected_organization', 'old org');
    await prefs.setString('user_data', 'old user');
    await prefs.setString('jwt_token', 'legacy');
    await connection.connect(next);
    expect((await old.read()).access, isNull);
    expect((await old.read()).refresh, isNull);
    expect((await fresh.read()).access, isNull);
    expect(prefs.containsKey('selected_organization'), isFalse);
    expect(prefs.containsKey('user_data'), isFalse);
    expect(prefs.containsKey('jwt_token'), isFalse);
    expect(await connection.savedOrigin(), next);
  });

  test('a disconnected client cannot finish a request or send to another host',
      () async {
    final pending = Completer<http.Response>();
    final sent = <http.Request>[];
    final client = ServerClient(first, MockClient((request) async {
      sent.add(request);
      return pending.future;
    }));
    final blocked = throwsA(isA<http.ClientException>());
    await expectLater(client.get(Uri.parse(next)), blocked);
    await expectLater(client.get(Uri.parse('$first:8443')), blocked);
    await expectLater(client.get(Uri.parse('http://one.example.com')), blocked);
    final future = client.get(Uri.parse(first));
    await Future<void>.delayed(Duration.zero);
    expect(sent.single.followRedirects, isFalse);
    client.close();
    pending.complete(http.Response('{}', 200));
    await expectLater(future, blocked);
    await expectLater(client.get(Uri.parse(first)), blocked);
    expect(sent, hasLength(1));
  });

  test('a new API client sends no prior token or organization', () async {
    ApiConfig.useServer(first);
    final old = ApiService()
      ..setAccessToken('previous')
      ..setOrganizationId('previous-org');
    AuthService.disconnect();
    expect(() => ApiConfig.baseUrl, throwsStateError);
    ApiConfig.useServer(await connection.connect(next));
    final current = ApiService();
    expect(current, isNot(same(old)));
    final sent = <http.Request>[];
    current.setClientForTesting(MockClient((request) async {
      sent.add(request);
      return http.Response('{}', 200);
    }));
    await current.get(ApiConfig.leads);
    expect(sent.single.url.origin, next);
    expect(sent.single.headers['Authorization'], isNull);
    expect(sent.single.headers['X-Organization-ID'], isNull);
    expect(AuthService().accessToken, isNull);
    AuthService.disconnect();
    ApiConfig.useServer('https://crm.example.com');
  });
}
