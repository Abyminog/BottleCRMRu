import 'dart:convert';

import 'package:bottle_crm/config/api_config.dart';
import 'package:bottle_crm/providers/access_mode.dart';
import 'package:bottle_crm/providers/team_provider.dart';
import 'package:bottle_crm/services/api_contract.dart';
import 'package:bottle_crm/services/api_service.dart';
import 'package:bottle_crm/services/auth_service.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const origin = 'https://test.example.org';
  late ProviderContainer container;
  late List<http.Request> sent;

  setUp(() {
    ApiConfig.useServer(origin);
    container = ProviderContainer();
    sent = [];
    apiContractViolations.clear();
    ApiService().setClientForTesting(
      MockClient((request) async {
        sent.add(request);
        final path = request.url.path;
        if (path == '/api/auth/mode/') {
          return http.Response('{"closed_access":true}', 200);
        }
        if (path == '/api/auth/local/') {
          return http.Response('{"change_required":true}', 202);
        }
        return http.Response('{}', 200);
      }),
    );
  });

  tearDown(() {
    container.dispose();
    AuthService.disconnect();
    ApiConfig.useServer('https://crm.example.com');
  });

  test('a temporary password yields no working session', () async {
    expect(await container.read(accessModeProvider(origin).future), isTrue);
    expect(
      await AuthService().localLogin('Sample', 'temporary', null),
      isFalse,
    );
    expect(AuthService().accessToken, isNull);
    expect(sent.last.headers['Authorization'], isNull);
    expect(jsonDecode(sent.last.body), {
      'login': 'Sample',
      'password': 'temporary',
    });
    expect(apiContractViolations, isEmpty);
  });

  test('team actions use a local login and reset by user id', () async {
    const id = '68b71d2b-ec67-4024-bd1f-54d409ec90dc';
    await container.read(teamProvider.future);
    final team = container.read(teamProvider.notifier);
    await team.addLocal(login: 'Sample', role: 'USER', password: 'temporary');
    await team.resetPassword(id, 'replacement');
    final writes = sent.where((r) => r.method == 'POST').toList();
    expect(writes.first.url.path, '/api/users/');
    expect(jsonDecode(writes.first.body), {
      'login': 'Sample',
      'role': 'USER',
      'password': 'temporary',
    });
    expect(writes.last.url.path, '/api/user/$id/password/');
    expect(jsonDecode(writes.last.body), {'password': 'replacement'});
    expect(apiContractViolations, isEmpty);
  });
}
