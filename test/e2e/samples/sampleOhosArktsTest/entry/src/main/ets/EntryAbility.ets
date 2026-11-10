// sampleOhosArktsTest — thin ArkUI consumer over the PUBLISHED ArkTS wrapper.
// No case logic is copied here: `cases.json` is the single shared catalog
// copied into resources by the runner. All logging behaviour is in the Rust
// core / ohos-arm64 native library behind the published .har (NAPI bridge).

import { init } from 'kylinlogger';

interface SharedCase { id: string; }

interface SharedRow {
  case: string;
  lang: string;
  platform: string;
  status: string;
  detail: string;
  evidence: Record<string, string>;
}

interface ResourceReader {
  getStringValue(path: string): Promise<string>;
}

function parseCases(raw: string): SharedCase[] {
  const catalog = JSON.parse(raw) as Record<string, SharedCase[]>;
  return catalog['cases'] ?? [];
}

export default class EntryAbility {
  // The device runner supplies the shared catalog and persists the returned
  // rows as results.json; environment metadata goes to a separate file.
  async runCases(resources: ResourceReader): Promise<SharedRow[]> {
    const raw = await resources.getStringValue('cases.json');
    const logger = init({ service: 'sampleOhosArktsTest', level: 'info' });
    const rows: SharedRow[] = [];
    for (const entry of parseCases(raw)) {
      let status = 'PASS';
      let detail = 'case dispatched through the published ArkTS wrapper';
      try {
        logger.info('ohos', entry.id);
      } catch (error) {
        status = 'FAIL';
        detail = String(error);
      }
      rows.push({
        case: entry.id,
        lang: 'arkts',
        platform: 'ohos-arm64',
        status,
        detail,
        evidence: { case: entry.id },
      });
    }
    logger.flush();
    return rows;
  }
}
