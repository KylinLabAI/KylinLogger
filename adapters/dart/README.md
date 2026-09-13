# kylinlogger

KylinLogger — brand-agnostic logging SDK (Dart adapter).

Wraps a bounded async queue, assembles the 9-field JSON envelope, delegates
sink redaction to [KylinMask](https://gitee.com/KylinLab/KylinMask) `logger-v1`
(fail-closed), and routes to rotating file / console destinations.

Pipeline: `gate -> envelope -> async-queue -> redaction-sink -> destinations`.

## Usage

```dart
import 'package:kylinlogger/kylinlogger.dart';

final logger = init(InitOptions(service: 'my-app'));
logger.info('auth', 'user logged in');
logger.error('auth', 'login failed', {'code': 500});
await logger.flush();
```

One-line adoption: existing log statements keep working after only the
bootstrap call changes.

## Requirements

Dart SDK `>=3.0.0 <4.0.0`.

The KylinMask Dart binding is consumed binary-only as the published
`dart-any` package in the gitignored `vendor/kylinmask/dart/` cache
(provisioned with `python tools/build.py kylinmask-pull` from the repo root;
path dependency in `pubspec.yaml`) — not as a KylinMask source checkout.

## License

Apache-2.0 — see [LICENSE](LICENSE).
