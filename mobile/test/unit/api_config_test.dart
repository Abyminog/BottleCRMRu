import 'package:bottle_crm/config/api_config.dart';
import 'package:bottle_crm/config/server_origin.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('no endpoints are available before selection', () {
    ApiConfig.useServer(null);
    expect(() => ApiConfig.refreshToken, throwsStateError);
    expect(() => ApiConfig.useServer('http://crm.example.com'),
        throwsArgumentError);
    ApiConfig.useServer('https://crm.example.com');
    expect(ApiConfig.refreshToken,
        'https://crm.example.com/api/auth/refresh-token/');
  });

  test('normalize an HTTPS origin without changing non-default ports', () {
    expect(serverOrigin('  HTTPS://CRM.example.com:443/ '),
        'https://crm.example.com');
    expect(serverOrigin('https://crm.example.com:8443/'),
        'https://crm.example.com:8443');
    expect(serverOrigin('https://192.0.2.1/'), 'https://192.0.2.1');
    expect(serverOrigin('https://[2001:db8::1]:8443/'),
        'https://[2001:db8::1]:8443');
  });

  test('reject malformed or ambiguous input', () {
    for (final input in [
      '',
      'crm.example.com',
      'https://',
      'http://crm.example.com',
      'https://user:pass@crm.example.com',
      'https://@crm.example.com',
      'https://crm.example.com/api',
      'https://crm.example.com//',
      'https://crm.example.com/..',
      'https://crm.example.com?key=data',
      'https://crm.example.com#',
      'https://crm.example.com:0',
      'https://crm.example.com:65536',
      'https://crm.example.com:',
      'https://a b',
      'https://-bad.example.com',
      'https://a..b',
      'https://example.com%2F',
      'https://999.1.1.1',
      'https://127.1',
      'https://[abc]',
      r'https://example.com\@other.example.com',
    ]) {
      expect(serverOrigin(input), isNull, reason: input);
    }
  });

  group('Microsoft sign-in', () {
    test('is off in an unconfigured build: no client id, no button', () {
      expect(ApiConfig.microsoftClientId, isEmpty);
      expect(ApiConfig.microsoftAndroidRedirectUri, isEmpty);
    });

    test('uses the selected origin for both endpoints', () {
      addTearDown(() => ApiConfig.useServer('https://crm.example.com'));
      ApiConfig.useServer(null);
      expect(() => ApiConfig.microsoftLogin, throwsStateError);
      expect(() => ApiConfig.authProviders, throwsStateError);
      for (final origin in [
        'https://one.example.com',
        'https://two.example.com:8443',
      ]) {
        ApiConfig.useServer(origin);
        expect(ApiConfig.microsoftLogin, '$origin/api/auth/microsoft/');
        expect(ApiConfig.authProviders, '$origin/api/auth/providers/');
      }
    });
  });
}
