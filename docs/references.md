# References

Detailed documents are maintained in the central documentation repo and exposed locally via symlinks — no cloning required.

## ⚠️ Prerequisite — clone the centralized doc repo first

`docs/engineering` and `docs/production` symlink into the centralized
document repo `kylin_app` (Gitee: `KylinLab/kylin_app`) and are not
committed to this repo. If you haven't cloned it, the symlinks are broken.

```
git clone https://gitee.com/KylinLab/kylin_app $KYLIN_APP_DIR
```

Verify:

```
readlink -f docs/engineering   # -> .../kylin_app/draft/KylinLogger/docs/engineering
readlink -f docs/production    # -> .../kylin_app/draft/KylinLogger/docs/production
```

## Standards (authoritative)

| Standard | Location | Role |
|---|---|---|
| Kylin SDK Architecture (SSoT) | `KylinLab.OPC/KylinAgents/knowledges/full-stack-software-engineer/SDKDevelopment/kylin-sdk-architecture.md` | the binding architecture for this SDK — core + C ABI + thin wrappers |
| Unified Logging Contract | `KylinLab.OPC/KylinAgents/knowledges/engineering-architecture/Observability/unified-logging-contract.md` | the functional "what" (envelope §3.1, levels §2.1, trace §3.2, device_id §3.3, redaction §6.3, destinations §6.6/6.7, paths §12) |
| Migration plan | `KylinLab.OPC/KylinLab.OPC.Engineering/KylinLogger/kylinlogger-migration-plan.md` | requirements + design + delivery for this repo |

## Repo Information

- **SourceRepo**: https://gitee.com/KylinLab/kylin_app/tree/master/draft/KylinLogger/docs
- **SourceRepoLocalFolder**: ~/dev/Workspace/KylinLogger/KylinLogger
- **SourceRepoLocalLocalDoc**: ~/dev/Workspace/KylinLogger/KylinLogger/docs

## Engineering

- **local folder** (symlink): `engineering` folder
- **repo**: https://gitee.com/KylinLab/kylin_app/tree/master/draft/KylinLogger/docs/engineering

### Local (via docs/engineering symlink)

| Doc | Symlink path | Covers |
|---|---|---|
| requirement.md | `docs/engineering/requirement.md` | PRD, roles, ACR-1..10, phases |
| solution.md | `docs/engineering/solution.md` | tech stack, architecture, module division |
| core_module_design.md | `docs/engineering/core_module_design.md` | module decomposition, security, test strategy |
| ui_design.md | `docs/engineering/ui_design.md` | adapter API surface, config schema, coverage matrix |
| tech_design.md | `docs/engineering/tech_design.md` | envelope schema, module contracts, error handling |
| ta_solution.md | `docs/engineering/ta_solution.md` | E2E/conformance strategy |
| ta_plan.md | `docs/engineering/ta_plan.md` | per-feature E2E plan |
| plan.md | `docs/engineering/plan.md` | implementation plan (Stage F) |
| module/*.md | `docs/engineering/module/` | per-module designs (9 modules) |

### Remote (fallback)

Fetch the same docs from Gitee: `https://gitee.com/KylinLab/kylin_app/tree/master/draft/KylinLogger/docs/engineering`

## Production

- **local folder** (symlink): `production` folder
- **repo**: https://gitee.com/KylinLab/kylin_app/tree/master/draft/KylinLogger/docs/production

## Task → Docs

| Task Type | Docs to Read |
|-----------|--------------|
| New feature | `requirement.md` → `tech_design.md` (relevant module) → `ui_design.md` (if API-facing) |
| API change | `tech_design.md` → `core_module_design.md` (module boundary) |
| Redaction change | `tech_design.md` §6.4 → `core_module_design.md` §4 (redaction seam) |
| Conformance change | `ta_solution.md` → `ta_plan.md` (fixture categories) |
| Bug fix | `requirement.md` (expected behavior) → `tech_design.md` (relevant module) |
| Architecture change | `solution.md` → `core_module_design.md` — do NOT change architecture without reading both |
