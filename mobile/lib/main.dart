import 'dart:async';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_crashlytics/firebase_crashlytics.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'config/api_config.dart';
import 'core/theme/theme.dart';
import 'providers/org_modules_provider.dart';
import 'routes/app_router.dart';
import 'screens/auth/server_gate.dart';
import 'services/api_service.dart';
import 'services/auth_service.dart';
import 'services/crash_reporting.dart';
import 'services/device_registration.dart';
import 'services/org_date.dart';
import 'services/push_messaging.dart';
import 'services/server_connection.dart';
import 'widgets/common/push_host.dart';

void main() async {
  // Request URLs and failed response bodies are logged with debugPrint, which
  // a release build would otherwise write to the device log.
  if (kReleaseMode) {
    debugPrint = (String? message, {int? wrapWidth}) {};
  }
  runZonedGuarded<Future<void>>(
    () async {
      WidgetsFlutterBinding.ensureInitialized();

      // Only a build configured with its own native Firebase project opts in.
      if (const bool.fromEnvironment('ENABLE_FIREBASE') &&
          !kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
        await Firebase.initializeApp();
        // Off in debug to avoid spamming the Crashlytics console with dev noise.
        await FirebaseCrashlytics.instance.setCrashlyticsCollectionEnabled(
          !kDebugMode,
        );
        FlutterError.onError =
            FirebaseCrashlytics.instance.recordFlutterFatalError;
        PlatformDispatcher.instance.onError = (error, stack) {
          FirebaseCrashlytics.instance.recordError(error, stack, fatal: true);
          return true;
        };
        PushMessaging.instance = FirebasePushMessaging();
      }

      // The IANA database behind every "today" default (`orgToday`).
      loadTimeZones();

      SystemChrome.setSystemUIOverlayStyle(
        const SystemUiOverlayStyle(
          statusBarColor: Colors.transparent,
          statusBarIconBrightness: Brightness.dark,
          systemNavigationBarColor: AppColors.surface,
          systemNavigationBarIconBrightness: Brightness.dark,
        ),
      );

      SystemChrome.setPreferredOrientations([
        DeviceOrientation.portraitUp,
        DeviceOrientation.portraitDown,
      ]);

      runApp(
        ServerGate(
          connection: ServerConnection(),
          activate: (origin) async {
            ApiConfig.useServer(origin);
            DeviceRegistration.instance = DeviceRegistration(ApiService());
            await AuthService().initialize();
            await CrashReporting.applyFromAuth(AuthService());
          },
          disconnect: AuthService.disconnect,
          child: const ProviderScope(child: BottleCRMApp()),
        ),
      );
    },
    (error, stack) {
      // Catch-all for anything that escaped the zone, e.g. errors from
      // microtasks scheduled before PlatformDispatcher.onError was wired.
      if (!kIsWeb && Firebase.apps.isNotEmpty &&
          defaultTargetPlatform == TargetPlatform.android) {
        FirebaseCrashlytics.instance.recordError(error, stack, fatal: true);
      } else {
        debugPrint(error.runtimeType.toString());
      }
    },
  );
}

/// BottleCRM - Main Application Widget
class BottleCRMApp extends ConsumerWidget {
  const BottleCRMApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final router = ref.watch(appRouterProvider);
    ref.watch(moduleOffListenerProvider);

    return MaterialApp.router(
      title: 'BottleCRM',
      debugShowCheckedModeBanner: false,

      // Theme
      theme: AppTheme.light,
      darkTheme: AppTheme.dark,
      themeMode: ThemeMode.light,

      // Router
      routerConfig: router,
      builder: (context, child) => PushHost(child: child ?? const SizedBox()),

      // Scroll behavior for smooth scrolling
      scrollBehavior: const MaterialScrollBehavior().copyWith(
        physics: const BouncingScrollPhysics(),
      ),
    );
  }
}
