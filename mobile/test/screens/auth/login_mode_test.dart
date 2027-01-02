import 'package:bottle_crm/config/api_config.dart';
import 'package:bottle_crm/providers/access_mode.dart';
import 'package:bottle_crm/screens/auth/login_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const origin = 'https://crm.example.com';

  for (final closed in [true, false]) {
    testWidgets('registration prompt matches closed access ($closed)', (
      tester,
    ) async {
      ApiConfig.useServer(origin);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            accessModeProvider(origin).overrideWith((ref) async => closed),
          ],
          child: const MaterialApp(home: LoginScreen()),
        ),
      );
      await tester.pumpAndSettle();

      expect(
        find.textContaining('start a free account'),
        closed ? findsNothing : findsOneWidget,
      );
      expect(
        find.text('Sign in with email code'),
        closed ? findsNothing : findsOneWidget,
      );
      expect(find.byType(TextField), closed ? findsNWidgets(2) : findsNothing);
      if (closed) {
        expect(find.text('Continue with Google'), findsNothing);
        expect(find.text('Continue with Microsoft'), findsNothing);
      }
    });
  }
}
