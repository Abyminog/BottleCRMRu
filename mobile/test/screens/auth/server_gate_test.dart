import 'dart:async';

import 'package:bottle_crm/screens/auth/server_gate.dart';
import 'package:bottle_crm/services/server_connection.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
  });

  for (final width in [390.0, 900.0]) {
    testWidgets('choose, restore and change a server at width $width',
        (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = Size(width, 844);
      tester.platformDispatcher.textScaleFactorTestValue = width == 390 ? 1.5 : 1;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetPhysicalSize);
      final opened = <String>[];
      var disconnects = 0;
      var available = false;
      final probes = <String>[];
      var cancelled = 0;
      final server = ServerConnection(
        client: () => MockClient.streaming((request, body) async {
          probes.add(request.url.origin);
          await body.drain<void>();
          // Keep the cancellation future in the widget test's fake clock.
          // The probe reads headers and cancels without waiting for the body.
          final response = StreamController<List<int>>(
            onCancel: () async {
              cancelled++;
            },
          );
          return http.StreamedResponse(
            response.stream,
            available ? 200 : 503,
            headers: {
              'allow': 'POST, OPTIONS',
              'content-type': 'application/json',
            },
          );
        }),
      );
      Widget gate() => ServerGate(
            connection: server,
            activate: (origin) async {
              opened.add(origin);
            },
            disconnect: () => disconnects++,
            child: MaterialApp(
              home: Builder(
                builder: (context) => Scaffold(
                  body: TextButton(
                    onPressed: ServerGate.changeServer(context),
                    child: const Text('Change server'),
                  ),
                ),
              ),
            ),
          );
      Future<void> connect(String text) async {
        await tester.enterText(find.byType(TextField), text);
        await tester.ensureVisible(find.text('Connect'));
        await tester.tap(find.text('Connect'));
        await tester.pumpAndSettle();
      }

      await tester.pumpWidget(gate());
      await tester.pumpAndSettle();
      expect(find.text('Change server'), findsNothing);
      expect(opened, isEmpty);
      await connect('http://one.example.com');
      expect(find.textContaining('Enter an HTTPS'), findsOneWidget);
      expect(probes, isEmpty);
      await connect('https://one.example.com');
      expect(find.textContaining('Could not connect'), findsOneWidget);
      expect(opened, isEmpty);
      available = true;
      await connect('https://one.example.com/');
      expect(opened.single, 'https://one.example.com');
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpWidget(gate());
      await tester.pumpAndSettle();
      expect(opened, ['https://one.example.com', 'https://one.example.com']);
      await tester.tap(find.text('Change server'));
      await tester.pumpAndSettle();
      expect(disconnects, 1);
      await connect('https://two.example.com');
      expect(opened.last, 'https://two.example.com');
      expect(probes, [
        'https://one.example.com', // Unavailable.
        'https://one.example.com', // Retry.
        'https://one.example.com', // Restore.
        'https://two.example.com', // Switch.
      ]);
      expect(cancelled, probes.length);
      expect(tester.takeException(), isNull);
    });
  }
}
