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

## License

Apache-2.0 — see [LICENSE](LICENSE).
